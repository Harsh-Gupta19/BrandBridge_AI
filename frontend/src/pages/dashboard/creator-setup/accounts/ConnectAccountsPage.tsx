import { CircleAlert, ShieldCheck, Sparkles } from "lucide-react";
import { useState } from "react";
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
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Field,
  FieldContent,
  FieldDescription,
  FieldLabel,
  FieldLegend,
  FieldSet,
  FieldTitle,
} from "@/components/ui/field";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { FormError } from "@/components/FormError";
import { useAuthStore } from "@/features/auth/authStore";
import { PLATFORMS, platformName } from "@/features/creators/setup/catalog";
import { useCreatorSetup, useSaveStep } from "@/features/creators/setup/useCreatorSetup";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { cn } from "@/lib/utils";
import { CreatorSetupStep, type Platform, type SocialAccount } from "@/services/Creators/types";
import { integrationService } from "@/services/Integrations/integrationService";
import { ConnectionMode } from "@/services/Integrations/types";

import { RailCard, RailFact } from "../RailCard";
import { SetupColumns } from "../SetupColumns";
import { SetupFooter } from "../SetupFooter";
import { ConnectDialog } from "./ConnectDialog";
import { PlatformAccountRow } from "./PlatformAccountRow";

import styles from "./ConnectAccountsPage.module.scss";

enum Fallback {
  Lookup = "LOOKUP",
  Manual = "MANUAL",
}

/** "priya.nair@site.in" -> "Priya Nair": a starting display name for a hand-made profile. */
function nameFromEmail(email: string) {
  return email
    .split("@")[0]
    .split(/[._-]+/)
    .filter(Boolean)
    .map((word) => word[0].toUpperCase() + word.slice(1))
    .join(" ");
}

// B01 · Connect accounts. The first connected account creates the creator profile.
export function ConnectAccountsPage() {
  const { profile, setProfile, reload } = useCreatorSetup();
  const email = useAuthStore((state) => state.user?.email ?? "");
  const [dialog, setDialog] = useState<{ platform: Platform; mode: ConnectionMode } | null>(null);
  const [toDisconnect, setToDisconnect] = useState<SocialAccount | null>(null);
  const [fallback, setFallback] = useState<Fallback | "">("");
  const [needOne, setNeedOne] = useState(false);

  const save = useSaveStep();
  const accounts = profile?.social_accounts ?? [];
  const accountFor = (platform: Platform) =>
    accounts.find((account) => account.platform === platform);

  const sync = useApi(
    (signal, account: SocialAccount) =>
      integrationService.sync(signal, account.platform, account.id),
    {
      onSuccess: (account) => {
        toast.success(
          trans("creatorSetup.connect.syncStarted", { platform: platformName(account.platform) }),
        );
        void reload();
      },
      onError: (error) => toast.error(error.message),
    },
  );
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

  const onContinue = () => {
    if (accounts.length) {
      void save.execute({ setup_step: CreatorSetupStep.ConnectAccounts });
    } else if (fallback === Fallback.Manual) {
      void save.execute({
        setup_step: CreatorSetupStep.ConnectAccounts,
        profile: profile ? undefined : { display_name: nameFromEmail(email) },
      });
    } else {
      setNeedOne(true);
    }
  };

  const modeFor = (platform: Platform) =>
    fallback === Fallback.Lookup &&
    PLATFORMS.find((info) => info.platform === platform)?.supportsPublicLookup
      ? ConnectionMode.PublicLookup
      : ConnectionMode.OAuth;

  return (
    <div className={cn(styles.root)}>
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
        <Card className="gap-0 pb-0 [--card-spacing:--spacing(6)]">
          <CardHeader className="border-b">
            <CardTitle className="text-lg">{trans("creatorSetup.connect.whereTitle")}</CardTitle>
            <CardDescription>{trans("creatorSetup.connect.whereDescription")}</CardDescription>
          </CardHeader>
          <ul>
            {PLATFORMS.map((info) => {
              const account = accountFor(info.platform);
              const mode = modeFor(info.platform);
              const lookupBlocked = fallback === Fallback.Lookup && !info.supportsPublicLookup;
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
                  connectDisabled={lookupBlocked}
                  onConnect={() => {
                    setNeedOne(false);
                    setDialog({ platform: info.platform, mode });
                  }}
                  onSync={() => account && void sync.execute(account)}
                  onDisconnect={() => account && setToDisconnect(account)}
                  syncing={sync.isLoading}
                />
              );
            })}
          </ul>
        </Card>

        <Alert className="bg-muted/60">
          <Sparkles aria-hidden />
          <AlertTitle>{trans("creatorSetup.connect.whyFirstTitle")}</AlertTitle>
          <AlertDescription>{trans("creatorSetup.connect.whyFirstBody")}</AlertDescription>
        </Alert>

        {!accounts.length ? (
          <Card className="[--card-spacing:--spacing(6)]">
            <CardHeader>
              <CardTitle>{trans("creatorSetup.connect.fallback.title")}</CardTitle>
              <CardDescription>
                {trans("creatorSetup.connect.fallback.description")}
              </CardDescription>
            </CardHeader>
            <CardContent>
              <FieldSet>
                <FieldLegend className="sr-only">
                  {trans("creatorSetup.connect.fallback.legend")}
                </FieldLegend>
                <RadioGroup
                  value={fallback}
                  onValueChange={(value) => {
                    setFallback(value as Fallback);
                    setNeedOne(false);
                  }}
                >
                  <FieldLabel htmlFor="fallback-lookup">
                    <Field orientation="horizontal">
                      <RadioGroupItem value={Fallback.Lookup} id="fallback-lookup" />
                      <FieldContent>
                        <FieldTitle>{trans("creatorSetup.connect.fallback.lookup")}</FieldTitle>
                        <FieldDescription>
                          {trans("creatorSetup.connect.fallback.lookupHint")}
                        </FieldDescription>
                      </FieldContent>
                    </Field>
                  </FieldLabel>
                  <FieldLabel htmlFor="fallback-manual">
                    <Field orientation="horizontal">
                      <RadioGroupItem value={Fallback.Manual} id="fallback-manual" />
                      <FieldContent>
                        <FieldTitle>{trans("creatorSetup.connect.fallback.manual")}</FieldTitle>
                        <FieldDescription>
                          {trans("creatorSetup.connect.fallback.manualHint")}
                        </FieldDescription>
                      </FieldContent>
                    </Field>
                  </FieldLabel>
                </RadioGroup>
                {fallback === Fallback.Lookup ? (
                  <FieldDescription>
                    {trans("creatorSetup.connect.fallback.lookupNote")}
                  </FieldDescription>
                ) : null}
              </FieldSet>
            </CardContent>
          </Card>
        ) : null}

        <div className="grid gap-3">
          {needOne ? (
            <FormError id="connect-need-one" message={trans("creatorSetup.connect.needOne")} />
          ) : null}
          <SetupFooter
            onContinue={onContinue}
            continueLabel={
              !accounts.length && fallback === Fallback.Manual
                ? trans("creatorSetup.actions.continueWithout")
                : undefined
            }
            saving={save.isLoading}
            error={save.error}
          />
        </div>
      </SetupColumns>

      {dialog ? (
        <ConnectDialog
          key={`${dialog.platform}-${dialog.mode}`}
          platform={dialog.platform}
          mode={dialog.mode}
          open
          onOpenChange={(open) => !open && setDialog(null)}
          profile={profile}
          defaultHandle={accountFor(dialog.platform)?.handle}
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
