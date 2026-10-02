import { ArrowRight, Building2, UserRoundPen } from "lucide-react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { Badge } from "@/components/ui/badge";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { type TranslationKey, trans } from "@/i18n";
import { cn } from "@/lib/utils";

import styles from "./HomePage.module.scss";

const portals: {
  to: string;
  titleKey: TranslationKey;
  descriptionKey: TranslationKey;
  icon: typeof Building2;
}[] = [
  {
    to: paths.dashboard.creatorPortal,
    titleKey: "nav.creatorPortal",
    descriptionKey: "home.creatorPortalDescription",
    icon: UserRoundPen,
  },
  {
    to: paths.dashboard.brandPortal,
    titleKey: "nav.brandPortal",
    descriptionKey: "home.brandPortalDescription",
    icon: Building2,
  },
];

export function HomePage() {
  return (
    <section className={cn(styles.root, "grid gap-8")}>
      <div className="grid gap-4">
        <Badge variant="outline" className="w-fit">
          {trans("home.badge")}
        </Badge>
        <h1 className="font-heading text-4xl leading-none font-bold tracking-tight sm:text-7xl">
          {trans("common.appName")}
        </h1>
        <p className="max-w-2xl text-lg text-muted-foreground">{trans("home.tagline")}</p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2" aria-label={trans("home.portalsLabel")}>
        {portals.map(({ to, titleKey, descriptionKey, icon: Icon }) => (
          <Link
            key={to}
            to={to}
            className="group rounded-xl focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
          >
            <Card className="h-full transition-colors group-hover:bg-accent">
              <CardHeader className="gap-2">
                <Icon className="size-6 text-primary" aria-hidden />
                <CardTitle className="flex items-center justify-between text-lg">
                  {trans(titleKey)}
                  <ArrowRight className="size-4 text-muted-foreground transition-transform group-hover:translate-x-1" />
                </CardTitle>
                <CardDescription>{trans(descriptionKey)}</CardDescription>
              </CardHeader>
            </Card>
          </Link>
        ))}
      </div>
    </section>
  );
}

export { HomePage as Component };
