import { CircleAlert, ShieldCheck, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { useMatch, useSearchParams } from "react-router-dom";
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
import { PLATFORMS, platformInfo, platformName } from "@/features/creators/setup/catalog";
import { useCreatorSetup, useSaveStep } from "@/features/creators/setup/useCreatorSetup";
import { paths } from "@/app/paths";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";
import { CreatorSetupStep, Platform, type SocialAccount } from "@/services/Creators/types";
import { integrationService } from "@/services/Integrations/integrationService";
import { ConnectionMode, type OAuthCompleteRequest } from "@/services/Integrations/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { RailCard, RailFact } from "../RailCard";
import { SetupColumns } from "../SetupColumns";
import { SetupFooter } from "../SetupFooter";
import { ConnectDialog } from "./ConnectDialog";
import { PlatformAccountRow } from "./PlatformAccountRow";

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
  const [searchParams, setSearchParams] = useSearchParams();
  // What Instagram or YouTube sent back after sign-in, read once; the URL is then cleaned so a
  // reload doesn't replay the single-use code.
  const [oauthReturn] = useState<OAuthCompleteRequest | null>(() => {
    const state = searchParams.get("state");
    return state
      ? {
          state,
          code: searchParams.get("code"),
          error:
            searchParams.get("error_reason") ??
            searchParams.get("error") ??
            searchParams.get("error_description"),
        }
      : null;
  });
  useEffect(() => {
    if (oauthReturn) setSearchParams({}, { replace: true });
  }, [oauthReturn, setSearchParams]);
  const openDialog = (platform: Platform) =>
    navigateTo(paths.dashboard.creatorSetup.connect(platform));
  const closeDialog = () => navigateTo(paths.dashboard.creatorSetup.accounts, { replace: true });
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

  return (
    <div className={styles.root}>
      <SetupColumns
        aside={
          <RailCard icon={ShieldCheck} title={trans("creatorSetup.connect.rail.title")}>
            <RailFact label={trans("creatorSetup.connect.rail.readLabel")}>
              {trans("creatorSetup.connect.rail.read")}
            </RailFact>
            <RailFact label={trans("creatorSetup.connect.rail.neverLabel")}>
              {trans("creatorSetup.connect.rail.never")}
            </RailFact>
            <RailFact label={trans("creatorSetup.connect.rail.keepLabel")}>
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
                  connectLabel={
                    mode === ConnectionMode.PublicLookup
                      ? trans("creatorSetup.connect.lookUp", {
                          platform: platformName(info.platform),
                        })
                      : trans("creatorSetup.connect.connect", {
                          platform: platformName(info.platform),
                        })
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
          profile={profile}
          defaultHandle={accountFor(dialogPlatform)?.handle}
          oauthReturn={oauthReturn}
          onConnected={(saved) => setProfile(saved)}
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
