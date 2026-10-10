import { EyeOff, ListChecks, Lock, LockOpen } from "lucide-react";

import { ErrorScreen } from "@/components/ErrorScreen";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuthStore } from "@/features/auth/authStore";
import { PUBLISH_THRESHOLD } from "@/features/creators/setup/setupFlow";
import { useApi } from "@/hooks/useApi";
import { trans, type TranslationKey } from "@/i18n";
import { cn } from "@/lib/utils";
import { creatorService } from "@/services/Creators/creatorService";

import { BrandSetupCard } from "./BrandSetupCard";
import { CreatorSetupCard, CreatorSetupCardSkeleton } from "./CreatorSetupCard";

import styles from "./HomePage.module.scss";

const openNow: TranslationKey[] = [
  "home.whileSettingUp.open.wall",
  "home.whileSettingUp.open.browse",
  "home.whileSettingUp.open.edit",
];
const unlocks: TranslationKey[] = [
  "home.whileSettingUp.locked.matched",
  "home.whileSettingUp.locked.invites",
  "home.whileSettingUp.locked.found",
];

// A03 · Setup hub. One checklist per role the user holds, and where to pick up.
export function HomePage() {
  const user = useAuthStore((state) => state.user);
  const isCreator = Boolean(user?.roles.includes("CREATOR"));
  const isBrand = Boolean(user?.roles.includes("BRAND"));
  const both = isCreator && isBrand;

  const creatorProfile = useApi(creatorService.getMine, { immediate: isCreator });

  const title = both
    ? trans("home.titleBoth")
    : isBrand
      ? trans("home.titleBrand")
      : trans("home.titleCreator");

  return (
    <section className={cn(styles.root, "grid gap-6")}>
      <header className="grid gap-1">
        <p className="text-xs font-semibold tracking-wider text-primary uppercase">
          {trans("home.eyebrow")}
        </p>
        <h1 className="font-heading text-3xl font-bold tracking-tight">{title}</h1>
        <p className="text-muted-foreground">
          {both ? trans("home.subtitleBoth") : trans("home.subtitleSingle")}
        </p>
      </header>

      <Alert className="bg-muted/50">
        <EyeOff aria-hidden />
        <AlertTitle>{trans("home.privacyTitle")}</AlertTitle>
        <AlertDescription>
          {trans("home.privacyBody", { threshold: Math.round(PUBLISH_THRESHOLD * 100) })}
        </AlertDescription>
      </Alert>

      <div
        role="group"
        className={cn("grid gap-6", both && "lg:grid-cols-2")}
        aria-label={trans("home.profilesLabel")}
      >
        {isCreator ? (
          creatorProfile.error ? (
            <ErrorScreen error={creatorProfile.error} onRetry={() => creatorProfile.execute()} />
          ) : creatorProfile.isLoading || creatorProfile.response === undefined ? (
            <CreatorSetupCardSkeleton />
          ) : (
            <CreatorSetupCard profile={creatorProfile.data ?? null} email={user?.email ?? ""} />
          )
        ) : null}
        {isBrand ? <BrandSetupCard /> : null}
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <ListChecks className="size-4 text-muted-foreground" aria-hidden />
            {trans("home.whileSettingUp.title")}
          </CardTitle>
        </CardHeader>
        <CardContent className={cn("grid gap-6", both ? "md:grid-cols-3" : "md:grid-cols-2")}>
          <div className="grid content-start gap-2">
            <p className="text-xs font-semibold tracking-wider text-muted-foreground uppercase">
              {trans("home.whileSettingUp.openNow")}
            </p>
            {openNow.map((key) => (
              <p key={key} className="flex items-center gap-2">
                <LockOpen className="size-4 text-success" aria-hidden />
                {trans(key)}
              </p>
            ))}
          </div>
          <div className="grid content-start gap-2">
            <p className="text-xs font-semibold tracking-wider text-muted-foreground uppercase">
              {trans("home.whileSettingUp.unlocks")}
            </p>
            {unlocks.map((key) => (
              <p key={key} className="flex items-center gap-2 text-muted-foreground">
                <Lock className="size-4" aria-hidden />
                {trans(key)}
              </p>
            ))}
          </div>
          {both ? (
            <p className="text-xs leading-relaxed text-muted-foreground">
              {trans("home.whileSettingUp.bothNote")}
            </p>
          ) : null}
        </CardContent>
      </Card>
    </section>
  );
}

export { HomePage as Component };
