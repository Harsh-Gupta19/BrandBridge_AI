import { AtSign, CircleAlert, PenLine, ShieldCheck, Sparkles } from "lucide-react";
import { useState } from "react";
import { useMatch } from "react-router-dom";
import { toast } from "sonner";

import { paths } from "@/app/paths";
import { RailCard, RailFact } from "@/pages/dashboard/creator-setup/RailCard";
import { SetupFooter } from "@/pages/dashboard/creator-setup/SetupFooter";
import { ConnectDialog } from "@/pages/dashboard/creator-setup/accounts/ConnectDialog";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { formatDate, formatDateTime } from "@/features/creators/setup/format";
import { type BrandProfile, BrandSetupStep } from "@/services/Brands/types";
import { audienceText, type PlatformInfo, platformInfo, platformName } from "@/features/creators/setup/catalog";
import { BRAND_PLATFORMS } from "@/features/brands/setup/catalog";
import { saveBrand, useBrandSetup, useSaveBrandStep } from "@/features/brands/setup/useBrandSetup";
import { useOAuthReturn } from "@/features/brands/setup/useOAuthReturn";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";
import { integrationService } from "@/services/Integrations/integrationService";
import { ConnectionMode } from "@/services/Integrations/types";
import { Platform, type SocialAccount, SocialAccountStatus } from "@/services/Creators/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { BrandSetupColumns } from "../BrandSetupColumns";
import { BrandAccountRow } from "./BrandAccountRow";
import { AddByHandleDialog } from "./AddByHandleDialog";

import styles from "./BrandConnectAccountsPage.module.scss";

// D01 · Connect accounts. The brand signs in to the accounts it posts from; the first read fills
// in the company profile. "Add by handle" and "Skip" are there for brands that can't sign in.
export function BrandConnectAccountsPage() {
  const { profile, setProfile, reload, goToStep } = useBrandSetup();
  const { navigateTo } = useAppNavigate();
  const routes = paths.dashboard.brandSetup;
  const connectMatch = useMatch(routes.connectPattern);
  const dialogPlatform = Object.values(Platform).find(
    (value) => value.toLowerCase() === connectMatch?.params.platform,
  );
  // The sign-in result that came back to this URL, for its own platform's dialog only.
  const oauth = useOAuthReturn(dialogPlatform);

  const [toDisconnect, setToDisconnect] = useState<SocialAccount | null>(null);
  const [handleOpen, setHandleOpen] = useState(false);
  const accounts = profile?.social_accounts ?? [];
  const accountFor = (platform: Platform) => accounts.find((a) => a.platform === platform);

  const save = useSaveBrandStep();
  // Skip: create the profile without an account and go straight to Company (D03).
  const skip = useSaveBrandStep({
    onSaved: () => goToStep(BrandSetupStep.Company),
  });

  const disconnect = useApi(
    (signal, account: SocialAccount) =>
      integrationService.disconnect(signal, account.platform, account.id),
    {
      onSuccess: () => {
        if (toDisconnect) {
          toast.success(
            trans("brandSetup.connect.disconnected", {
              platform: platformName(toDisconnect.platform),
            }),
          );
        }
        setToDisconnect(null);
        void reload();
      },
      onError: (error) => toast.error(error.message),
    },
  );

  const modeFor = (platform: Platform) =>
    platformInfo(platform).supportsOAuth ? ConnectionMode.OAuth : ConnectionMode.PublicLookup;

  const saveConnection = async (signal: AbortSignal, connectionId: string) => {
    const { data } = await saveBrand(signal, profile, {
      setup_step: BrandSetupStep.ConnectAccounts,
      social_accounts: [{ connection_id: connectionId }],
    });
    return data;
  };

  const meta = (info: PlatformInfo, account?: SocialAccount) => {
    if (!account) {
      return info.optional
        ? trans("brandSetup.connect.optional")
        : trans("brandSetup.connect.required");
    }
    if (account.status === SocialAccountStatus.HandleOnly) {
      return trans("brandSetup.connect.handleOnlyMeta", { handle: account.handle });
    }
    return trans("brandSetup.connect.accountMeta", {
      handle: account.handle,
      audience: audienceText(info.platform, account.metrics?.followers ?? null),
      when: formatDateTime(account.last_synced_at),
    });
  };

  const details = (account: SocialAccount) => {
    switch (account.status) {
      case SocialAccountStatus.Expired:
        return trans("brandSetup.connect.expiredLine");
      case SocialAccountStatus.HandleOnly:
        return trans("brandSetup.connect.handleOnlyLine");
      default:
        return account.verified_by_oauth
          ? `${trans("brandSetup.connect.readLine")} · ${trans("brandSetup.connect.validUntil", {
              date: formatDate(account.token_expires_at),
            })}`
          : trans("brandSetup.connect.publicLine");
    }
  };

  return (
    <div className={styles.root}>
      <BrandSetupColumns
        aside={
          <RailCard icon={ShieldCheck} title={trans("brandSetup.connect.rail.title")}>
            <RailFact label={trans("creatorSetup.connect.rail.readLabel")}>
              {trans("brandSetup.connect.rail.read")}
            </RailFact>
            <RailFact label={trans("creatorSetup.connect.rail.neverLabel")}>
              {trans("brandSetup.connect.rail.never")}
            </RailFact>
            <RailFact label={trans("creatorSetup.connect.rail.keepLabel")}>
              {trans("brandSetup.connect.rail.keep")}
            </RailFact>
          </RailCard>
        }
      >
        <Card className={mergeClassProp(common.cardRoomy, styles.platformsCard)}>
          <CardHeader className={styles.platformsHeader}>
            <CardTitle className={common.cardTitle}>
              {trans("brandSetup.connect.whereTitle")}
            </CardTitle>
            <CardDescription>{trans("brandSetup.connect.whereDescription")}</CardDescription>
          </CardHeader>
          <ul>
            {BRAND_PLATFORMS.map((info) => {
              const account = accountFor(info.platform);
              const name = platformName(info.platform);
              return (
                <BrandAccountRow
                  key={info.platform}
                  info={info}
                  account={account}
                  meta={meta(info, account)}
                  details={account ? details(account) : null}
                  connectLabel={
                    modeFor(info.platform) === ConnectionMode.PublicLookup
                      ? trans("creatorSetup.connect.lookUp", { platform: name })
                      : trans("creatorSetup.connect.connect", { platform: name })
                  }
                  onConnect={() => navigateTo(routes.connect(info.platform))}
                  onDisconnect={() => account && setToDisconnect(account)}
                />
              );
            })}
          </ul>
        </Card>

        <Alert className={common.calloutMuted}>
          <Sparkles aria-hidden />
          <AlertTitle>{trans("brandSetup.connect.whyTitle")}</AlertTitle>
          <AlertDescription>{trans("brandSetup.connect.whyBody")}</AlertDescription>
        </Alert>

        {!accounts.length ? (
          <Card size="sm">
            <CardHeader>
              <CardTitle className={common.cardTitle}>
                {trans("brandSetup.connect.fallback.title")}
              </CardTitle>
              <CardDescription>{trans("brandSetup.connect.fallback.description")}</CardDescription>
            </CardHeader>
            <CardContent className={styles.fallbacks}>
              <button type="button" className={styles.fallback} onClick={() => setHandleOpen(true)}>
                <AtSign className={styles.fallbackIcon} aria-hidden />
                <span className={common.textColumn}>
                  <span className={styles.fallbackTitle}>
                    {trans("brandSetup.connect.fallback.byHandle")}
                  </span>
                  <span className={common.hint}>
                    {trans("brandSetup.connect.fallback.byHandleHint")}
                  </span>
                </span>
              </button>
              <button
                type="button"
                className={styles.fallback}
                disabled={skip.isLoading}
                onClick={() => void skip.execute({ setup_step: BrandSetupStep.ConnectAccounts })}
              >
                <PenLine className={styles.fallbackIcon} aria-hidden />
                <span className={common.textColumn}>
                  <span className={styles.fallbackTitle}>
                    {trans("brandSetup.connect.fallback.skip")}
                  </span>
                  <span className={common.hint}>
                    {trans("brandSetup.connect.fallback.skipHint")}
                  </span>
                </span>
              </button>
              {skip.error ? (
                <Alert variant="destructive">
                  <CircleAlert aria-hidden />
                  <AlertDescription>{skip.error.message}</AlertDescription>
                </Alert>
              ) : null}
            </CardContent>
          </Card>
        ) : (
          <div className={common.rowWrap}>
            <Button type="button" variant="link" onClick={() => setHandleOpen(true)}>
              <AtSign data-icon="inline-start" />
              {trans("brandSetup.connect.fallback.byHandle")}
            </Button>
          </div>
        )}

        {/* Brands may go on without an account (V8): the same save, then straight to Company. */}
        <SetupFooter
          onContinue={() => void save.execute({ setup_step: BrandSetupStep.ConnectAccounts })}
          continueLabel={
            accounts.length ? undefined : trans("brandSetup.connect.continueWithout")
          }
          saving={save.isLoading || skip.isLoading}
          error={save.error ?? skip.error}
        />
      </BrandSetupColumns>

      {dialogPlatform ? (
        <ConnectDialog
          key={dialogPlatform}
          platform={dialogPlatform}
          mode={modeFor(dialogPlatform)}
          open
          onOpenChange={(open) => {
            if (open) return;
            oauth.consume();
            navigateTo(routes.accounts, { replace: true });
          }}
          defaultHandle={accountFor(dialogPlatform)?.handle}
          oauthReturn={oauth.forPlatform(dialogPlatform)}
          // The creator dialog, reused for a brand: `brand` saves to the brand profile, reads the
          // profile and followers only, and says so. The creator-profile props aren't used.
          profile={null}
          onConnected={() => undefined}
          brand={{
            profileId: profile?.id ?? null,
            save: saveConnection,
            onSaved: (saved) => setProfile(saved as BrandProfile),
            access: {
              read: trans("brandSetup.connect.rail.read"),
              never: trans("brandSetup.connect.rail.never"),
            },
          }}
        />
      ) : null}

      <AddByHandleDialog
        open={handleOpen}
        onOpenChange={setHandleOpen}
        profile={profile}
        onAdded={(saved, platform) => {
          setProfile(saved);
          toast.success(trans("brandSetup.connect.added", { platform: platformName(platform) }));
        }}
      />

      <AlertDialog open={Boolean(toDisconnect)} onOpenChange={(open) => !open && setToDisconnect(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {trans("brandSetup.connect.disconnectDialog.title", {
                platform: toDisconnect ? platformName(toDisconnect.platform) : "",
              })}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {trans("brandSetup.connect.disconnectDialog.description")}
            </AlertDialogDescription>
          </AlertDialogHeader>
          {disconnect.error ? (
            <Alert variant="destructive">
              <CircleAlert aria-hidden />
              <AlertDescription>{disconnect.error.message}</AlertDescription>
            </Alert>
          ) : null}
          <AlertDialogFooter>
            <AlertDialogCancel>{trans("brandSetup.connect.disconnectDialog.cancel")}</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              disabled={disconnect.isLoading}
              onClick={(event) => {
                event.preventDefault();
                if (toDisconnect) void disconnect.execute(toDisconnect);
              }}
            >
              {trans("brandSetup.connect.disconnectDialog.confirm")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

export { BrandConnectAccountsPage as Component };
