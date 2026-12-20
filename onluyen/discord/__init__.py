"""Discord Bot package: 55 slash commands, prefix parser, 1-message upsert, gateway, and Excel snapshots."""

from .auth_notices import DiscordAuthNotifier
from .channels import (
    CHANNEL_CATEGORIES,
    ChannelMessenger,
    DiscordRestClient,
    DiscordStateStore,
    DiscordSyncWorker,
    auto_map_guild_channels,
    build_account_embed_payload,
    get_bot_token,
    is_discord_disabled,
    normalize_discord_category,
    resolve_discord_channel,
)
from .commands import (
    COMMAND_MAP,
    SLASH_COMMANDS,
    build_command_payloads,
    build_help_payload,
    map_interaction_action,
    map_slash_action,
    register_commands,
)
from .components import DiscordActionExecutor, format_qa_for_discord, format_stats_for_discord, identity_is_admin
from .gateway import DiscordGatewayService
from .key_vault import KEY_VAULT_CATEGORY, KEY_VAULT_DEFAULT_NAME, DiscordKeyVault
from .prefix import DiscordCommandQueue, parse_prefix_command, resolve_discord_account
from .snapshot import SnapshotLoop, accounts_snapshot_fingerprint

__all__ = [
    "CHANNEL_CATEGORIES",
    "COMMAND_MAP",
    "ChannelMessenger",
    "DiscordActionExecutor",
    "DiscordAuthNotifier",
    "DiscordCommandQueue",
    "DiscordGatewayService",
    "DiscordKeyVault",
    "DiscordRestClient",
    "DiscordStateStore",
    "DiscordSyncWorker",
    "KEY_VAULT_CATEGORY",
    "KEY_VAULT_DEFAULT_NAME",
    "SLASH_COMMANDS",
    "SnapshotLoop",
    "accounts_snapshot_fingerprint",
    "auto_map_guild_channels",
    "build_account_embed_payload",
    "build_command_payloads",
    "build_help_payload",
    "format_qa_for_discord",
    "format_stats_for_discord",
    "get_bot_token",
    "identity_is_admin",
    "is_discord_disabled",
    "map_interaction_action",
    "map_slash_action",
    "normalize_discord_category",
    "parse_prefix_command",
    "register_commands",
    "resolve_discord_account",
    "resolve_discord_channel",
]
