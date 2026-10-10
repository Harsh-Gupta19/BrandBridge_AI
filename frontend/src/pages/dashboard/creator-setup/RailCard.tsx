import { Eye, EyeOff, Lock, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { trans } from "@/i18n";
import { cn } from "@/lib/utils";

type RailCardProps = {
  icon: LucideIcon;
  title: string;
  subtitle?: string;
  children: ReactNode;
  tone?: "card" | "muted";
};

// A note in the setup rail: "What we read, exactly", "Why we ask"…
export function RailCard({ icon: Icon, title, subtitle, children, tone = "card" }: RailCardProps) {
  return (
    <Card
      size="sm"
      className={cn("[--card-spacing:--spacing(5)]", tone === "muted" && "bg-muted/60")}
    >
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-sm">
          <Icon className="size-4 text-muted-foreground" aria-hidden />
          {title}
        </CardTitle>
        {subtitle ? <CardDescription className="text-xs">{subtitle}</CardDescription> : null}
      </CardHeader>
      <CardContent className="grid gap-3 text-xs leading-relaxed">{children}</CardContent>
    </Card>
  );
}

/** A label column and its explanation: "WE READ  Followers, views…". */
export function RailFact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[5.5rem_1fr] gap-3">
      <span className="font-semibold tracking-wider text-muted-foreground uppercase">{label}</span>
      <span>{children}</span>
    </div>
  );
}

/** Whether brands see a field: "Minimum budget · Hidden". */
export function RailVisibility({
  title,
  hint,
  shown,
}: {
  title: string;
  hint: string;
  shown: boolean;
}) {
  const Icon = shown ? Eye : EyeOff;
  return (
    <div className="grid grid-cols-[auto_1fr_auto] items-start gap-x-2 gap-y-0.5">
      <Icon
        className={cn("mt-0.5 size-3.5", shown ? "text-success" : "text-muted-foreground")}
        aria-hidden
      />
      <span className="font-medium">{title}</span>
      {shown ? (
        <Badge className="bg-success/15 text-success">
          {trans("creatorSetup.rates.rail.shown")}
        </Badge>
      ) : (
        <Badge variant="secondary">
          <Lock aria-hidden />
          {trans("creatorSetup.rates.rail.hidden")}
        </Badge>
      )}
      <span className="col-start-2 col-end-4 text-muted-foreground">{hint}</span>
    </div>
  );
}
