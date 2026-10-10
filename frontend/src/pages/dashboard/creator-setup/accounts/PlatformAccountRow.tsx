import {
  BadgeCheck,
  Check,
  CircleAlert,
  CircleCheck,
  Globe,
  Plug,
  RefreshCw,
  Unplug,
} from "lucide-react";

import { PlatformIcon } from "@/components/PlatformIcon";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { audienceText, type PlatformInfo, platformName } from "@/features/creators/setup/catalog";
import { formatDate, formatDateTime } from "@/features/creators/setup/format";
import { trans, type TranslationKey } from "@/i18n";
import { type SocialAccount, SocialAccountStatus } from "@/services/Creators/types";

const permissionKeys: Record<string, TranslationKey> = {
  read_posts_and_stats: "creatorSetup.connect.permission.read_posts_and_stats",
  read_only: "creatorSetup.connect.permission.read_only",
  public_data: "creatorSetup.connect.permission.public_data",
};

export function AccountStatusBadge({ account }: { account?: SocialAccount }) {
  if (!account) {
    return <Badge variant="secondary">{trans("creatorSetup.connect.status.notConnected")}</Badge>;
  }
  switch (account.status) {
    case SocialAccountStatus.Verified:
      return (
        <Badge className="bg-success/15 text-success">
          <BadgeCheck aria-hidden />
          {trans("creatorSetup.connect.status.verified")}
        </Badge>
      );
    case SocialAccountStatus.Public:
      return (
        <Badge variant="outline">
          <Globe aria-hidden />
          {trans("creatorSetup.connect.status.public")}
        </Badge>
      );
    case SocialAccountStatus.Syncing:
      return (
        <Badge className="bg-warning/15 text-warning">
          <RefreshCw className="animate-spin" aria-hidden />
          {trans("creatorSetup.connect.status.syncing")}
        </Badge>
      );
    case SocialAccountStatus.Expired:
      return (
        <Badge className="bg-warning/15 text-warning">
          <CircleAlert aria-hidden />
          {trans("creatorSetup.connect.status.expired")}
        </Badge>
      );
    case SocialAccountStatus.Failed:
      return <Badge variant="destructive">{trans("creatorSetup.connect.status.failed")}</Badge>;
  }
}

type PlatformAccountRowProps = {
  info: PlatformInfo;
  account?: SocialAccount;
  /** Label for the connect button: "Connect Instagram" or "Look up YouTube". */
  connectLabel: string;
  connectDisabled?: boolean;
  onConnect: () => void;
  onSync: () => void;
  onDisconnect: () => void;
  syncing: boolean;
};

// One platform in "Where you post": its status, what we read, and connect / sync / disconnect.
export function PlatformAccountRow({
  info,
  account,
  connectLabel,
  connectDisabled,
  onConnect,
  onSync,
  onDisconnect,
  syncing,
}: PlatformAccountRowProps) {
  const name = platformName(info.platform);
  const expired = account?.status === SocialAccountStatus.Expired;

  return (
    <li className="grid gap-3 border-t px-6 py-5 first:border-t-0">
      <div className="flex flex-wrap items-start gap-4">
        <PlatformIcon platform={info.platform} variant="tile" size="lg" />
        <div className="grid min-w-0 flex-1 gap-0.5">
          <p className="flex flex-wrap items-center gap-2 font-heading font-semibold">
            {name}
            <AccountStatusBadge account={account} />
          </p>
          <p className="text-sm text-muted-foreground">
            {account
              ? trans("creatorSetup.connect.accountMeta", {
                  handle: account.handle,
                  audience: audienceText(info.platform, account.metrics?.followers ?? null),
                  when: formatDateTime(account.last_synced_at),
                })
              : info.optional
                ? trans("creatorSetup.connect.optional")
                : trans("creatorSetup.connect.required")}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {account && !expired ? (
            <>
              <Button variant="outline" onClick={onSync} disabled={syncing}>
                {syncing ? <Spinner /> : <RefreshCw data-icon="inline-start" />}
                {syncing
                  ? trans("creatorSetup.connect.syncing")
                  : trans("creatorSetup.connect.syncNow")}
              </Button>
              <Button
                variant="ghost"
                className="text-destructive hover:text-destructive"
                onClick={onDisconnect}
              >
                <Unplug data-icon="inline-start" />
                {trans("creatorSetup.connect.disconnect")}
              </Button>
            </>
          ) : (
            <Button
              onClick={onConnect}
              disabled={connectDisabled}
              variant={info.optional ? "outline" : "default"}
            >
              <Plug data-icon="inline-start" />
              {expired ? trans("creatorSetup.connect.reconnect") : connectLabel}
            </Button>
          )}
        </div>
      </div>

      {account ? (
        <div className="grid gap-2 sm:pl-14">
          <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
            {expired ? (
              <>
                <CircleAlert className="size-3.5 text-warning" aria-hidden />
                {trans("creatorSetup.connect.expiredLine")}
              </>
            ) : (
              <>
                <CircleCheck className="size-3.5 text-success" aria-hidden />
                {trans("creatorSetup.connect.readLine", { count: account.content_items_count })}
                {" · "}
                {account.verified_by_oauth
                  ? trans("creatorSetup.connect.validUntil", {
                      date: formatDate(account.token_expires_at),
                    })
                  : trans("creatorSetup.connect.publicLine")}
              </>
            )}
          </p>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="text-muted-foreground">
              {trans("creatorSetup.connect.permissions")}
            </span>
            {account.permissions.map((permission) => (
              <Badge key={permission} variant="outline" className="font-normal">
                <Check aria-hidden />
                {permissionKeys[permission] ? trans(permissionKeys[permission]) : permission}
              </Badge>
            ))}
          </div>
        </div>
      ) : null}
    </li>
  );
}
