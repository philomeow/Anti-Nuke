import time
import os
from collections import defaultdict, deque
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

import storage

load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")

intents = discord.Intents.default()
intents.members = True
intents.message_content = True
intents.guilds = True
intents.moderation = True

bot = commands.Bot(command_prefix="", intents=intents)

action_trackers: dict[str, dict[int, deque]] = defaultdict(lambda: defaultdict(deque))
message_trackers: dict[int, deque] = defaultdict(deque)


def is_whitelisted(member: discord.Member, cfg: dict) -> bool:
    if member.id == member.guild.owner_id:
        return True
    if member.id in cfg.get("whitelist_user_ids", []):
        return True
    if any(r.id in cfg.get("whitelist_role_ids", []) for r in getattr(member, "roles", [])):
        return True
    return False


async def get_log_channel(guild: discord.Guild, cfg: dict):
    channel_id = cfg.get("log_channel_id")
    if not channel_id:
        return None
    channel = guild.get_channel(channel_id)
    if channel is None:
        try:
            channel = await guild.fetch_channel(channel_id)
        except discord.HTTPException:
            channel = None
    return channel


async def send_log(guild: discord.Guild, cfg: dict, embed: discord.Embed):
    channel = await get_log_channel(guild, cfg)
    if channel:
        try:
            await channel.send(embed=embed)
        except discord.HTTPException:
            pass


def record_action(kind: str, actor_id: int, window_seconds: int) -> int:
    now = time.time()
    dq = action_trackers[kind][actor_id]
    dq.append(now)
    while dq and now - dq[0] > window_seconds:
        dq.popleft()
    return len(dq)


async def lockdown_guild(guild: discord.Guild):
    everyone = guild.default_role
    for channel in guild.text_channels:
        try:
            overwrite = channel.overwrites_for(everyone)
            if overwrite.send_messages is not False:
                overwrite.send_messages = False
                await channel.set_permissions(everyone, overwrite=overwrite)
        except discord.HTTPException:
            continue


async def punish(guild: discord.Guild, user_id: int, action: str, reason: str, cfg: dict):
    member = guild.get_member(user_id)
    try:
        if action == "ban":
            await guild.ban(discord.Object(id=user_id), reason=reason)
        elif action == "kick" and member is not None:
            await member.kick(reason=reason)
    except discord.Forbidden:
        embed = discord.Embed(
            title="權限不足",
            description=f"<@{user_id}> ({reason})",
            color=discord.Color.orange(),
        )
        await send_log(guild, cfg, embed)
        return False
    except discord.HTTPException as e:
        embed = discord.Embed(
            title="處理失敗",
            description=f"<@{user_id}> {action}: {e}",
            color=discord.Color.orange(),
        )
        await send_log(guild, cfg, embed)
        return False
    return True


NUKE_ACTION_MAP = {
    discord.AuditLogAction.channel_delete: ("channel_delete", "ban"),
    discord.AuditLogAction.channel_create: ("channel_create", "ban"),
    discord.AuditLogAction.role_delete:    ("role_delete", "ban"),
    discord.AuditLogAction.role_create:    ("role_create", "ban"),
    discord.AuditLogAction.kick:           ("member_kick", "ban"),
    discord.AuditLogAction.ban:            ("member_ban", "ban"),
    discord.AuditLogAction.webhook_create: ("webhook_create", "ban"),
}


@bot.event
async def on_audit_log_entry_create(entry: discord.AuditLogEntry):
    guild = entry.guild
    actor = entry.user
    if actor is None or actor.id == bot.user.id:
        return

    mapping = NUKE_ACTION_MAP.get(entry.action)
    if mapping is None:
        return
    kind, action = mapping

    cfg = storage.get_config(guild.id)

    member = guild.get_member(actor.id)
    if member is not None and is_whitelisted(member, cfg):
        return
    if actor.id == guild.owner_id:
        return

    th_cfg = cfg["thresholds"].get(kind)
    if th_cfg is None:
        return

    count = record_action(kind, actor.id, th_cfg["seconds"])

    if count >= th_cfg["count"]:
        reason = f"{kind} {count}/{th_cfg['seconds']}"
        success = await punish(guild, actor.id, action, reason, cfg)

        embed = discord.Embed(
            title="Anti-Nuke",
            description=f"<@{actor.id}> (`{actor.id}`)\n{kind}\n{count}/{th_cfg['seconds']}\n{action}: {success}",
            color=discord.Color.red(),
            timestamp=datetime.now(timezone.utc),
        )
        await send_log(guild, cfg, embed)

        if kind in ("channel_delete", "role_delete"):
            await lockdown_guild(guild)
            lock_embed = discord.Embed(
                title="Lockdown",
                description="/antinuke unlock",
                color=discord.Color.dark_red(),
            )
            await send_log(guild, cfg, lock_embed)


@bot.event
async def on_member_join(member: discord.Member):
    if not member.bot:
        return
    cfg = storage.get_config(member.guild.id)
    account_age_days = (datetime.now(timezone.utc) - member.created_at).days

    if account_age_days < cfg.get("new_bot_grace_days", 0):
        embed = discord.Embed(
            title="New Bot",
            description=(
                f"<@{member.id}> (`{member.id}`)\n"
                f"{member.created_at.strftime('%Y-%m-%d')} ({account_age_days})"
            ),
            color=discord.Color.gold(),
            timestamp=datetime.now(timezone.utc),
        )
        await send_log(member.guild, cfg, embed)


def looks_like_scam(content: str, keywords: list[str]) -> bool:
    lower = content.lower()
    return any(kw in lower for kw in keywords)


@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or message.guild is None:
        return

    cfg = storage.get_config(message.guild.id)
    member = message.author
    if isinstance(member, discord.Member) and is_whitelisted(member, cfg):
        await bot.process_commands(message)
        return

    content = message.content or ""
    now = time.time()
    scam_keywords = [k.lower() for k in cfg.get("scam_keywords", [])]
    spam_cfg = cfg["spam"]

    triggered_reason = None

    if looks_like_scam(content, scam_keywords):
        triggered_reason = "keyword"

    dq = message_trackers[member.id]
    dq.append((now, message.channel.id, hash(content.strip().lower())))
    window = spam_cfg["window_seconds"]
    while dq and now - dq[0][0] > window:
        dq.popleft()

    distinct_channels = {c for _, c, _ in dq}
    if len(distinct_channels) >= spam_cfg["same_content_channels"]:
        triggered_reason = triggered_reason or f"channels: {len(distinct_channels)}"

    content_hashes = [h for _, _, h in dq]
    if content_hashes:
        most_common_count = max(content_hashes.count(h) for h in set(content_hashes))
        if most_common_count >= spam_cfg["duplicate_message_threshold"]:
            triggered_reason = triggered_reason or f"duplicates: {most_common_count}"

    if triggered_reason:
        try:
            await message.delete()
        except discord.HTTPException:
            pass

        success = await punish(message.guild, member.id, "kick", triggered_reason, cfg)

        embed = discord.Embed(
            title="Spam / Scam",
            description=(
                f"<@{member.id}> (`{member.id}`)\n"
                f"<#{message.channel.id}>\n"
                f"{triggered_reason}\n"
                f"{success}\n"
                f"{content[:200]!r}"
            ),
            color=discord.Color.orange(),
            timestamp=datetime.now(timezone.utc),
        )
        await send_log(message.guild, cfg, embed)
        return

    await bot.process_commands(message)


antinuke_group = app_commands.Group(name="antinuke", description="antinuke")


def _require_manage_guild():
    return app_commands.checks.has_permissions(manage_guild=True)


@antinuke_group.command(name="log_channel", description="log_channel")
@_require_manage_guild()
async def set_log_channel(interaction: discord.Interaction, channel: discord.TextChannel):
    cfg = storage.get_config(interaction.guild_id)
    cfg["log_channel_id"] = channel.id
    await storage.save_config(interaction.guild_id, cfg)
    await interaction.response.send_message(f"{channel.mention}", ephemeral=True)


@antinuke_group.command(name="whitelist_add", description="whitelist_add")
@_require_manage_guild()
async def whitelist_add(interaction: discord.Interaction, member: discord.Member):
    cfg = storage.get_config(interaction.guild_id)
    ids = set(cfg.get("whitelist_user_ids", []))
    ids.add(member.id)
    cfg["whitelist_user_ids"] = list(ids)
    await storage.save_config(interaction.guild_id, cfg)
    await interaction.response.send_message(f"{member.mention}", ephemeral=True)


@antinuke_group.command(name="whitelist_remove", description="whitelist_remove")
@_require_manage_guild()
async def whitelist_remove(interaction: discord.Interaction, member: discord.Member):
    cfg = storage.get_config(interaction.guild_id)
    ids = set(cfg.get("whitelist_user_ids", []))
    ids.discard(member.id)
    cfg["whitelist_user_ids"] = list(ids)
    await storage.save_config(interaction.guild_id, cfg)
    await interaction.response.send_message(f"{member.mention}", ephemeral=True)


@antinuke_group.command(name="whitelist_role_add", description="whitelist_role_add")
@_require_manage_guild()
async def whitelist_role_add(interaction: discord.Interaction, role: discord.Role):
    cfg = storage.get_config(interaction.guild_id)
    ids = set(cfg.get("whitelist_role_ids", []))
    ids.add(role.id)
    cfg["whitelist_role_ids"] = list(ids)
    await storage.save_config(interaction.guild_id, cfg)
    await interaction.response.send_message(f"{role.mention}", ephemeral=True)


THRESHOLD_CHOICES = [
    app_commands.Choice(name="channel_delete", value="channel_delete"),
    app_commands.Choice(name="channel_create", value="channel_create"),
    app_commands.Choice(name="role_delete", value="role_delete"),
    app_commands.Choice(name="role_create", value="role_create"),
    app_commands.Choice(name="member_kick", value="member_kick"),
    app_commands.Choice(name="member_ban", value="member_ban"),
    app_commands.Choice(name="webhook_create", value="webhook_create"),
]


@antinuke_group.command(name="threshold", description="threshold")
@_require_manage_guild()
@app_commands.choices(action=THRESHOLD_CHOICES)
async def set_threshold(interaction: discord.Interaction, action: app_commands.Choice[str], count: int, seconds: int):
    cfg = storage.get_config(interaction.guild_id)
    cfg["thresholds"][action.value] = {"count": count, "seconds": seconds}
    await storage.save_config(interaction.guild_id, cfg)
    await interaction.response.send_message(f"{action.name}: {count}/{seconds}", ephemeral=True)


@antinuke_group.command(name="keyword_add", description="keyword_add")
@_require_manage_guild()
async def keyword_add(interaction: discord.Interaction, keyword: str):
    cfg = storage.get_config(interaction.guild_id)
    kws = cfg.get("scam_keywords", [])
    if keyword.lower() not in [k.lower() for k in kws]:
        kws.append(keyword)
    cfg["scam_keywords"] = kws
    await storage.save_config(interaction.guild_id, cfg)
    await interaction.response.send_message(f"{keyword}", ephemeral=True)


@antinuke_group.command(name="keyword_remove", description="keyword_remove")
@_require_manage_guild()
async def keyword_remove(interaction: discord.Interaction, keyword: str):
    cfg = storage.get_config(interaction.guild_id)
    kws = [k for k in cfg.get("scam_keywords", []) if k.lower() != keyword.lower()]
    cfg["scam_keywords"] = kws
    await storage.save_config(interaction.guild_id, cfg)
    await interaction.response.send_message(f"{keyword}", ephemeral=True)


@antinuke_group.command(name="new_bot_grace_days", description="new_bot_grace_days")
@_require_manage_guild()
async def set_new_bot_grace_days(interaction: discord.Interaction, days: int):
    cfg = storage.get_config(interaction.guild_id)
    cfg["new_bot_grace_days"] = days
    await storage.save_config(interaction.guild_id, cfg)
    await interaction.response.send_message(f"{days}", ephemeral=True)


@antinuke_group.command(name="show", description="show")
@_require_manage_guild()
async def show_config(interaction: discord.Interaction):
    cfg = storage.get_config(interaction.guild_id)
    log_channel = f"<#{cfg['log_channel_id']}>" if cfg.get("log_channel_id") else ""
    whitelist_users = ", ".join(f"<@{i}>" for i in cfg.get("whitelist_user_ids", []))
    whitelist_roles = ", ".join(f"<@&{i}>" for i in cfg.get("whitelist_role_ids", []))
    thresholds_text = "\n".join(
        f"{k}: {v['count']}/{v['seconds']}" for k, v in cfg["thresholds"].items()
    )
    keywords_text = ", ".join(cfg.get("scam_keywords", []))

    embed = discord.Embed(title="Config", color=discord.Color.blurple())
    embed.add_field(name="log_channel", value=log_channel or "None", inline=False)
    embed.add_field(name="whitelist_users", value=whitelist_users or "None", inline=False)
    embed.add_field(name="whitelist_roles", value=whitelist_roles or "None", inline=False)
    embed.add_field(name="thresholds", value=thresholds_text or "None", inline=False)
    embed.add_field(name="new_bot_grace_days", value=str(cfg.get("new_bot_grace_days", 0)), inline=False)
    embed.add_field(name="scam_keywords", value=keywords_text[:1000] or "None", inline=False)
    await interaction.response.send_message(embed=embed, ephemeral=True)


@antinuke_group.command(name="reset", description="reset")
@_require_manage_guild()
async def reset_config_cmd(interaction: discord.Interaction):
    await storage.reset_config(interaction.guild_id)
    await interaction.response.send_message("reset", ephemeral=True)


@antinuke_group.command(name="unlock", description="unlock")
@_require_manage_guild()
async def unlock_guild(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    everyone = interaction.guild.default_role
    for channel in interaction.guild.text_channels:
        overwrite = channel.overwrites_for(everyone)
        overwrite.send_messages = None
        try:
            await channel.set_permissions(everyone, overwrite=overwrite)
        except discord.HTTPException:
            continue
    await interaction.followup.send("unlocked", ephemeral=True)


@antinuke_group.error
async def antinuke_group_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.MissingPermissions):
        await interaction.response.send_message("MissingPermissions", ephemeral=True)
    else:
        if interaction.response.is_done():
            await interaction.followup.send(f"{error}", ephemeral=True)
        else:
            await interaction.response.send_message(f"{error}", ephemeral=True)


bot.tree.add_command(antinuke_group)


@bot.event
async def on_guild_join(guild: discord.Guild):
    await storage.ensure_guild(guild.id)


@bot.event
async def on_ready():
    await bot.tree.sync()
    print(f"{bot.user} ({bot.user.id})")
    print(f"{len(bot.guilds)}")
    for g in bot.guilds:
        await storage.ensure_guild(g.id)


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("DISCORD_TOKEN")
    bot.run(TOKEN)

