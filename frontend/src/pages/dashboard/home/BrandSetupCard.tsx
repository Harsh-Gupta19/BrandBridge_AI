import { ArrowRight, Building2, Circle, CircleDashed } from "lucide-react";

import { paths } from "@/app/paths";
import { CompletenessBar } from "@/components/CompletenessBar";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardFooter, CardHeader } from "@/components/ui/card";
import { useAuthStore } from "@/features/auth/authStore";
import { PUBLISH_THRESHOLD } from "@/features/creators/setup/setupFlow";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans, type TranslationKey } from "@/i18n";
import { cn } from "@/lib/utils";

const steps: { labelKey: TranslationKey; sectionKey: TranslationKey }[] = [
  { labelKey: "home.brand.checklist.company", sectionKey: "home.brand.sections.company" },
  { labelKey: "home.brand.checklist.products", sectionKey: "home.brand.sections.products" },
  { labelKey: "home.brand.checklist.campaign", sectionKey: "home.brand.sections.campaign" },
];

// Brand setup (D01–D02) is built after the creator flow; until then this card only routes there.
export function BrandSetupCard() {
  const setActiveRole = useAuthStore((state) => state.setActiveRole);
  const { navigateTo } = useAppNavigate();

  return (
    <Card className="[--card-spacing:--spacing(6)]">
      <CardHeader className="grid-cols-[auto_1fr_auto] items-center gap-x-3">
        <Avatar size="lg" className="row-span-2 rounded-lg after:rounded-lg">
          <AvatarFallback className="rounded-lg bg-primary text-primary-foreground">
            <Building2 className="size-5" aria-hidden />
          </AvatarFallback>
        </Avatar>
        <h2 className="font-heading text-lg font-semibold">{trans("home.brand.title")}</h2>
        <Badge variant="secondary" className="row-span-2 self-start">
          {trans("home.status.notStarted")}
        </Badge>
        <p className="text-sm text-muted-foreground">{trans("home.brand.subline")}</p>
      </CardHeader>

      <CardContent className="grid flex-1 content-start gap-4">
        <div className="grid gap-2">
          <p className="flex items-baseline gap-2">
            <span className="font-heading text-3xl font-bold">0%</span>
            <span className="text-sm text-muted-foreground">
              {trans("home.percentComplete", { threshold: Math.round(PUBLISH_THRESHOLD * 100) })}
            </span>
          </p>
          <CompletenessBar
            score={0}
            threshold={PUBLISH_THRESHOLD}
            label={trans("creatorSetup.meter.title")}
          />
        </div>
        <ul className="grid gap-1" aria-label={trans("home.checklistLabel")}>
          {steps.map(({ labelKey, sectionKey }, index) => (
            <li
              key={labelKey}
              className={cn(
                "flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm",
                index === 0 && "bg-accent font-medium",
              )}
            >
              {index === 0 ? (
                <CircleDashed className="size-4 text-primary" aria-hidden />
              ) : (
                <Circle className="size-4 text-muted-foreground" aria-hidden />
              )}
              <span className="flex-1">{trans(labelKey)}</span>
              {index === 0 ? <Badge>{trans("home.next")}</Badge> : null}
              <span className="hidden text-xs text-muted-foreground sm:inline">
                {trans(sectionKey)}
              </span>
            </li>
          ))}
        </ul>
      </CardContent>

      <CardFooter className="justify-between gap-3">
        <Button
          size="lg"
          onClick={() => {
            setActiveRole("BRAND");
            navigateTo(paths.dashboard.brandPortal);
          }}
        >
          {trans("home.brand.start")}
          <ArrowRight data-icon="inline-end" />
        </Button>
        <span className="text-xs text-muted-foreground">{trans("home.brand.startsWith")}</span>
      </CardFooter>
    </Card>
  );
}
