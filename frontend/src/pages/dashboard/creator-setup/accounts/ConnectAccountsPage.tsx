import { CircleAlert, ShieldCheck, Sparkles } from "lucide-react";
import { useState } from "react";
import { useMatch } from "react-router-dom";
import { toast } from "sonner";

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
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { FormError } from "@/components/FormError";
import { ConnectDialog } from "@/components/social/ConnectDialog";
import { PlatformAccountRow } from "@/components/social/PlatformAccountRow";
import { formatDate, formatDateTime } from "@/features/creators/setup/format";
import {
  audienceText,
  PLATFORMS,
  type PlatformInfo,
  platformInfo,
  platformName,
} from "@/features/social/platforms";
import { useCreatorSetup, useSaveStep } from "@/features/creators/setup/useCreatorSetup";
import { paths } from "@/app/paths";
import { useOAuthReturn } from "@/features/social/useOAuthReturn";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";
import { creatorService } from "@/services/Creators/creatorService";
import { CreatorSetupStep } from "@/services/Creators/types";
import {
  Platform,
  ProfileKind,
  type SocialAccount,
  SocialAccountStatus,
} from "@/services/Social/types";
import { integrationService } from "@/services/Integrations/integrationService";
import { ConnectionMode } from "@/services/Integrations/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { RailCard, RailFact } from "@/components/setup/RailCard";
import { SetupColumns } from "../SetupColumns";
import { SetupFooter } from "@/components/setup/SetupFooter";

import styles from "./ConnectAccountsPage.module.scss";

// B01 · Connect accounts. The first connected account creates the creator profile.
export function ConnectAccountsPage() {
  const { profile, setProfile, reload } = useCreatorSetup();
  const { navigateTo } = useAppNavigate();
  // The connect dialog lives in the URL (…/accounts/connect/{platform}), so a reload or the
  // platform's sign-in redirect lands back on it.
  const connectMatch = useMatch(paths.dashboard.creatorSetup.connectPattern);
  const dialogPlatform = Object.values(Platform).find(
    (value) => value.toLowerCase() === connectMatch?.params.platform,
  );
  // The sign-in result that came back to this URL, for its own platform's dialog only.
  const oauth = useOAuthReturn(dialogPlatform);
  const openDialog = (platform: Platform) =>
    navigateTo(paths.dashboard.creatorSetup.connect(platform));
  const closeDialog = () => {
    oauth.consume();
    navigateTo(paths.dashboard.creatorSetup.accounts, { replace: true });
  };
  const [toDisconnect, setToDisconnect] = useState<SocialAccount | null>(null);
  const [needOne, setNeedOne] = useState(false);

  const save = useSaveStep();
  const accounts = profile?.social_accounts ?? [];
  const accountFor = (platform: Platform) =>
    accounts.find((account) => account.platform === platform);

  const disconnect = useApi(
    (signal, account: SocialAccount) =>
      integrationService.disconnect(signal, account.platform, account.id),
    {
      onSuccess: () => {
        if (toDisconnect) {
          toast.success(
            trans("creatorSetup.connect.disconnected", {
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

  // Setup moves on only once at least one account is connected; the API enforces it too.
  const onContinue = () => {
    if (accounts.length) {
      void save.execute({ setup_step: CreatorSetupStep.ConnectAccounts });
    } else {
      setNeedOne(true);
    }
  };

  // Bluesky is read publicly; Instagram and YouTube need the creator to sign in.
  const modeFor = (platform: Platform) =>
    platformInfo(platform).supportsOAuth ? ConnectionMode.OAuth : ConnectionMode.PublicLookup;

  // POST /creators the first time, PUT /creators/{id} after; the server stores the account.
  const saveConnection = async (signal: AbortSignal, connectionId: string) => {
    const body = {
      setup_step: CreatorSetupStep.ConnectAccounts,
      social_accounts: [{ connection_id: connectionId }],
    };
    const { data } = profile
      ? await creatorService.update(signal, profile.id, body)
      : await creatorService.create(signal, body);
    return data;
  };

  const accountMeta = (info: PlatformInfo, account?: SocialAccount) =>
    account
      ? trans("creatorSetup.connect.accountMeta", {
          handle: account.handle,
          audience: audienceText(info.platform, account.metrics?.followers ?? null),
          when: formatDateTime(account.last_synced_at),
        })
      : info.optional
        ? trans("creatorSetup.connect.optional")
        : trans("creatorSetup.connect.required");

  const accountDetails = (account: SocialAccount) =>
    account.status === SocialAccountStatus.Expired ? (
      trans("creatorSetup.connect.expiredLine")
    ) : (
      <>
        {trans("creatorSetup.connect.readLine", { count: account.content_items_count })}
        {" · "}
        {account.verified_by_oauth
          ? trans("creatorSetup.connect.validUntil", {
              date: formatDate(account.token_expires_at),
            })
          : trans("creatorSetup.connect.publicLine")}
      </>
    );

  return (
    <div className={styles.root}>
      <SetupColumns
        aside={
          <RailCard icon={ShieldCheck} title={trans("creatorSetup.connect.rail.title")}>
            <RailFact label={trans("social.access.readLabel")}>
              {trans("creatorSetup.connect.rail.read")}
            </RailFact>
            <RailFact label={trans("social.access.neverLabel")}>
              {trans("creatorSetup.connect.rail.never")}
            </RailFact>
            <RailFact label={trans("social.access.keepLabel")}>
              {trans("creatorSetup.connect.rail.keep")}
            </RailFact>
          </RailCard>
        }
      >
        <Card className={mergeClassProp(common.cardRoomy, styles.platformsCard)}>
          <CardHeader className={styles.platformsHeader}>
            <CardTitle className={common.cardTitle}>{trans("creatorSetup.connect.whereTitle")}</CardTitle>
            <CardDescription>{trans("creatorSetup.connect.whereDescription")}</CardDescription>
          </CardHeader>
          <ul>
            {PLATFORMS.map((info) => {
              const account = accountFor(info.platform);
              const mode = modeFor(info.platform);
              return (
                <PlatformAccountRow
                  key={info.platform}
                  info={info}
                  account={account}
                  meta={accountMeta(info, account)}
                  details={account ? accountDetails(account) : null}
                  connectLabel={
                    mode === ConnectionMode.PublicLookup
                      ? trans("social.actions.lookUp", { platform: platformName(info.platform) })
                      : trans("social.actions.connect", { platform: platformName(info.platform) })
                  }
                  onConnect={() => {
                    setNeedOne(false);
                    openDialog(info.platform);
                  }}
                  // A sync reads the account again through the same connect flow.
                  onSync={() => openDialog(info.platform)}
                  onDisconnect={() => account && setToDisconnect(account)}
                  syncing={false}
                />
              );
            })}
          </ul>
        </Card>

        <Alert className={common.calloutMuted}>
          <Sparkles aria-hidden />
          <AlertTitle>{trans("creatorSetup.connect.whyFirstTitle")}</AlertTitle>
          <AlertDescription>{trans("creatorSetup.connect.whyFirstBody")}</AlertDescription>
        </Alert>

        <div className={common.stack}>
          {needOne ? (
            <FormError id="connect-need-one" message={trans("creatorSetup.connect.needOne")} />
          ) : null}
          <SetupFooter onContinue={onContinue} saving={save.isLoading} error={save.error} />
        </div>
      </SetupColumns>

      {dialogPlatform ? (
        <ConnectDialog
          key={dialogPlatform}
          platform={dialogPlatform}
          mode={modeFor(dialogPlatform)}
          open
          onOpenChange={(open) => !open && closeDialog()}
          profileKind={ProfileKind.Creator}
          profileId={profile?.id ?? null}
          save={saveConnection}
          defaultHandle={accountFor(dialogPlatform)?.handle}
          oauthReturn={oauth.forPlatform(dialogPlatform)}
          onConnected={(saved) => setProfile(saved)}
          access={{
            read: trans("creatorSetup.connect.rail.read"),
            never: trans("creatorSetup.connect.rail.never"),
          }}
        />
      ) : null}

      <AlertDialog
        open={Boolean(toDisconnect)}
        onOpenChange={(open) => !open && setToDisconnect(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {trans("creatorSetup.connect.disconnectDialog.title", {
                platform: toDisconnect ? platformName(toDisconnect.platform) : "",
              })}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {trans("creatorSetup.connect.disconnectDialog.description")}
            </AlertDialogDescription>
          </AlertDialogHeader>
          {disconnect.error ? (
            <Alert variant="destructive">
              <CircleAlert aria-hidden />
              <AlertDescription>{disconnect.error.message}</AlertDescription>
            </Alert>
          ) : null}
          <AlertDialogFooter>
            <AlertDialogCancel>
              {trans("creatorSetup.connect.disconnectDialog.cancel")}
            </AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              disabled={disconnect.isLoading}
              onClick={(event) => {
                event.preventDefault();
                if (toDisconnect) void disconnect.execute(toDisconnect);
              }}
            >
              {trans("creatorSetup.connect.disconnectDialog.confirm")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

export { ConnectAccountsPage as Component };
