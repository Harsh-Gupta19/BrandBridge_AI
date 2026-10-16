import { AtSign, Check, CircleAlert, CircleCheck, Plug, Unplug } from "lucide-react";
import type { ReactNode } from "react";

import { PlatformIcon } from "@/components/PlatformIcon";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { type PlatformInfo, platformName } from "@/features/creators/setup/catalog";
import { trans, type TranslationKey } from "@/i18n";
import { AccountStatusBadge } from "@/pages/dashboard/creator-setup/accounts/PlatformAccountRow";
import { type SocialAccount, SocialAccountStatus } from "@/services/Creators/types";
import common from "@/common.module.scss";

// Same look as the creator's B01 row: its styles are reused as they are.
import styles from "@/pages/dashboard/creator-setup/accounts/PlatformAccountRow.module.scss";

const permissionKeys: Record<string, TranslationKey> = {
  read_profile_and_followers: "brandSetup.connect.permission.read_profile_and_followers",
  read_only: "creatorSetup.connect.permission.read_only",
  public_data: "creatorSetup.connect.permission.public_data",
};

/** The creator's status badge, plus "Handle only" for an Instagram added without sign-in. */
export function BrandAccountStatusBadge({ account }: { account?: SocialAccount }) {
  if (account?.status === SocialAccountStatus.HandleOnly) {
    return (
      <Badge variant="outline">
        <AtSign aria-hidden />
        {trans("brandSetup.connect.handleOnly")}
      </Badge>
    );
  }
  return <AccountStatusBadge account={account} />;
}

type BrandAccountRowProps = {
  info: PlatformInfo;
  account?: SocialAccount;
  /** The line under the name: the account and its audience, or what connecting does. */
  meta: string;
  /** Once connected: what was read (profile and followers) or the reconnect warning. */
  details?: ReactNode;
  /** "Connect Instagram" or "Look up Bluesky". */
  connectLabel: string;
  connectDisabled?: boolean;
  onConnect: () => void;
  onDisconnect: () => void;
};

// One platform in D01 "Where your brand posts". Like the creator row (PlatformAccountRow), but a
// brand account is read once for its profile and followers, so there is no "Sync now" and the
// lines say what was read for a brand.
export function BrandAccountRow({
  info,
  account,
  meta,
  details,
  connectLabel,
  connectDisabled,
  onConnect,
  onDisconnect,
}: BrandAccountRowProps) {
  const expired = account?.status === SocialAccountStatus.Expired;

  return (
    <li className={styles.root}>
      <div className={styles.summary}>
        <PlatformIcon platform={info.platform} variant="tile" size="lg" />
        <div className={common.textColumn}>
          <p className={styles.name}>
            {platformName(info.platform)}
            <BrandAccountStatusBadge account={account} />
          </p>
          <p className={common.mutedText}>{meta}</p>
        </div>
        <div className={common.rowWrap}>
          {account && !expired ? (
            <Button variant="ghost" className={styles.disconnectButton} onClick={onDisconnect}>
              <Unplug data-icon="inline-start" />
              {trans("creatorSetup.connect.disconnect")}
            </Button>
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
              <span className={styles.permissionsLabel}>
                {trans("creatorSetup.connect.permissions")}
              </span>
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
