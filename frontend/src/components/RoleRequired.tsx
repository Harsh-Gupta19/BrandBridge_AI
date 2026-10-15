import { Building2, UserRound } from "lucide-react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { buttonVariants } from "@/components/ui/button";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty";
import { trans } from "@/i18n";
import type { UserRole } from "@/services/Auth/types";

import styles from "./RoleRequired.module.scss";

// A signed-in user opened a page for a role their account doesn't have (e.g. a creator-only
// account on the brand portal). Say why, instead of silently sending them home.
export function RoleRequired({ role, email }: { role: UserRole; email: string }) {
  const brand = role === "BRAND";
  const Icon = brand ? Building2 : UserRound;
  return (
    <Empty className={styles.root}>
      <EmptyHeader>
        <EmptyMedia variant="icon">
          <Icon />
        </EmptyMedia>
        <EmptyTitle>
          {brand ? trans("roleRequired.brandTitle") : trans("roleRequired.creatorTitle")}
        </EmptyTitle>
        <EmptyDescription>
          {brand
            ? trans("roleRequired.brandBody", { email })
            : trans("roleRequired.creatorBody", { email })}
        </EmptyDescription>
      </EmptyHeader>
      <EmptyContent>
        <Link to={paths.dashboard.home} className={buttonVariants()}>
          {trans("roleRequired.home")}
        </Link>
        <p className={styles.hint}>{trans("roleRequired.howTo")}</p>
      </EmptyContent>
    </Empty>
  );
}
