import {
  AtSign,
  BadgeCheck,
  Check,
  CircleAlert,
  CircleCheck,
  Globe,
  Plug,
  RefreshCw,
  Unplug,
} from "lucide-react";
import type { ReactNode } from "react";

import { PlatformIcon } from "@/components/PlatformIcon";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { type PlatformInfo, platformName } from "@/features/social/platforms";
import { trans, type TranslationKey } from "@/i18n";
import { type SocialAccount, SocialAccountStatus } from "@/services/Social/types";
import common from "@/common.module.scss";

import styles from "./PlatformAccountRow.module.scss";

const permissionKeys: Record<string, TranslationKey> = {
  read_posts_and_stats: "social.permission.read_posts_and_stats",
  read_profile_and_followers: "social.permission.read_profile_and_followers",
  read_only: "social.permission.read_only",
  public_data: "social.permission.public_data",
};

export function AccountStatusBadge({ account }: { account?: SocialAccount }) {
  if (!account) {
    return <Badge variant="secondary">{trans("social.status.notConnected")}</Badge>;
  }
  switch (account.status) {
    case SocialAccountStatus.Verified:
      return (
        <Badge className={common.badgeSuccess}>
          <BadgeCheck aria-hidden />
          {trans("social.status.verified")}
        </Badge>
      );
    case SocialAccountStatus.Public:
      return (
        <Badge variant="outline">
          <Globe aria-hidden />
          {trans("social.status.public")}
        </Badge>
      );
    case SocialAccountStatus.HandleOnly:
      return (
        <Badge variant="outline">
          <AtSign aria-hidden />
          {trans("social.status.handleOnly")}
        </Badge>
      );
    case SocialAccountStatus.Syncing:
      return (
        <Badge className={common.badgeWarning}>
          <RefreshCw className={common.spin} aria-hidden />
          {trans("social.status.syncing")}
        </Badge>
      );
    case SocialAccountStatus.Expired:
      return (
        <Badge className={common.badgeWarning}>
          <CircleAlert aria-hidden />
          {trans("social.status.expired")}
        </Badge>
      );
    case SocialAccountStatus.Failed:
      return <Badge variant="destructive">{trans("social.status.failed")}</Badge>;
  }
}

type PlatformAccountRowProps = {
  info: PlatformInfo;
  account?: SocialAccount;
  /** The line under the name: the account and its audience, or what connecting does. */
  meta: string;
  /** Once connected: what was read (creators: posts; brands: profile and followers). */
  details?: ReactNode;
  /** Label for the connect button: "Connect Instagram" or "Look up Bluesky". */
  connectLabel: string;
  connectDisabled?: boolean;
  onConnect: () => void;
  /** Leave out where an account is read once (brands): no "Sync now" button. */
  onSync?: () => void;
  onDisconnect: () => void;
  syncing?: boolean;
};

// One platform in a "Where you post" card, for a creator or a brand: logo, name and status,
// the account line and connect / sync / disconnect; once connected, what was read and the
// permissions granted.
export function PlatformAccountRow({
  info,
  account,
  meta,
  details,
  connectLabel,
  connectDisabled,
  onConnect,
  onSync,
  onDisconnect,
  syncing = false,
}: PlatformAccountRowProps) {
  const expired = account?.status === SocialAccountStatus.Expired;

  return (
    <li className={styles.root}>
      <div className={styles.summary}>
        <PlatformIcon platform={info.platform} variant="tile" size="lg" />
        <div className={common.textColumn}>
          <p className={styles.name}>
            {platformName(info.platform)}
            <AccountStatusBadge account={account} />
          </p>
          <p className={common.mutedText}>{meta}</p>
        </div>
        <div className={common.rowWrap}>
          {account && !expired ? (
            <>
              {onSync ? (
                <Button variant="outline" onClick={onSync} disabled={syncing}>
                  {syncing ? <Spinner /> : <RefreshCw data-icon="inline-start" />}
                  {syncing ? trans("social.actions.syncing") : trans("social.actions.syncNow")}
                </Button>
              ) : null}
              <Button variant="ghost" className={styles.disconnectButton} onClick={onDisconnect}>
                <Unplug data-icon="inline-start" />
                {trans("social.actions.disconnect")}
              </Button>
            </>
          ) : (
            <Button
              onClick={onConnect}
              disabled={connectDisabled}
              variant={info.optional ? "outline" : "default"}
            >
              <Plug data-icon="inline-start" />
              {expired ? trans("social.actions.reconnect") : connectLabel}
            </Button>
          )}
        </div>
      </div>

      {account ? (
        <div className={styles.details}>
          {details ? (
            <p className={styles.statusLine}>
              {expired ? (
                <CircleAlert className={styles.statusIconWarning} aria-hidden />
              ) : (
                <CircleCheck className={styles.statusIconOk} aria-hidden />
              )}
              {details}
            </p>
          ) : null}
          {account.permissions.length ? (
            <div className={styles.permissions}>
              <span className={styles.permissionsLabel}>{trans("social.permissions")}</span>
              {account.permissions.map((permission) => (
                <Badge key={permission} variant="outline" className={styles.permission}>
                  <Check aria-hidden />
                  {permissionKeys[permission] ? trans(permissionKeys[permission]) : permission}
                </Badge>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}
    </li>
  );
}
