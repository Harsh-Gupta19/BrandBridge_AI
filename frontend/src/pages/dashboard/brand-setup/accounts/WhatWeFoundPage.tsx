import { CircleDashed, Info, ListTodo, Users } from "lucide-react";

import { ErrorScreen } from "@/components/ErrorScreen";
import { PlatformIcon } from "@/components/PlatformIcon";
import { RailCard } from "@/pages/dashboard/creator-setup/RailCard";
import { SetupFooter } from "@/pages/dashboard/creator-setup/SetupFooter";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { COUNTRIES } from "@/features/creators/setup/catalog";
import { initials } from "@/features/creators/setup/format";
import { audienceText, platformName } from "@/features/creators/setup/catalog";
import { useBrandSetup, useSaveBrandStep } from "@/features/brands/setup/useBrandSetup";
import { useApi } from "@/hooks/useApi";
import { trans, type TranslationKey } from "@/i18n";
import { brandService } from "@/services/Brands/brandService";
import { type BrandFound, BrandSetupStep, type FoundField } from "@/services/Brands/types";
import common from "@/common.module.scss";

import { BrandSetupColumns } from "../BrandSetupColumns";

import styles from "./WhatWeFoundPage.module.scss";

const leftKeys: Record<BrandFound["remaining"][number], TranslationKey> = {
  industry: "brandSetup.found.left.industry",
  city: "brandSetup.found.left.city",
  contact: "brandSetup.found.left.contact",
  billing: "brandSetup.found.left.billing",
  products: "brandSetup.found.left.products",
  guidelines: "brandSetup.found.left.guidelines",
};

function FoundValue({ entry, brandName }: { entry: FoundField; brandName: string }) {
  if (!entry.value) return <span className={common.mutedText}>{trans("brandSetup.found.notFound")}</span>;
  if (entry.field === "logo_uri") {
    return (
      <Avatar className={styles.logo}>
        <AvatarImage src={entry.value} alt="" />
        <AvatarFallback>{initials(brandName)}</AvatarFallback>
      </Avatar>
    );
  }
  if (entry.field === "country_code") {
    const country = COUNTRIES.find((item) => item.code === entry.value);
    return <>{country ? trans(country.labelKey) : entry.value}</>;
  }
  return <span className={styles.value}>{entry.value}</span>;
}

// D02 · What we found. What the first read filled in, the account each value came from, and
// what is left to add on D03/D04.
export function WhatWeFoundPage() {
  const { profile, goToStep } = useBrandSetup();
  const found = useApi(brandService.getFound, { immediate: true });
  const save = useSaveBrandStep();

  if (!profile) return null;
  const data = found.data;
  const nothingRead = data ? data.fields.every((entry) => !entry.value) : false;

  return (
    <BrandSetupColumns
      aside={
        <RailCard icon={Users} title={trans("brandSetup.found.followersTitle")}>
          {profile.social_accounts.map((account) => (
            <p key={account.id} className={styles.follower}>
              <PlatformIcon platform={account.platform} size="sm" />
              <span className={styles.followerName}>{platformName(account.platform)}</span>
              <span className={common.numeric}>
                {account.metrics ? audienceText(account.platform, account.metrics.followers) : "—"}
              </span>
            </p>
          ))}
          <p className={common.hint}>{trans("brandSetup.found.followersHint")}</p>
        </RailCard>
      }
    >
      {found.error ? (
        <ErrorScreen error={found.error} onRetry={() => void found.execute()} />
      ) : (
        <Card className={common.cardRoomy}>
          <CardHeader>
            <CardTitle className={common.cardTitle}>{trans("brandSetup.found.tableTitle")}</CardTitle>
            <CardDescription>{trans("brandSetup.found.tableDescription")}</CardDescription>
          </CardHeader>
          <CardContent>
            {!data ? (
              <div className={common.stack} aria-busy aria-label={trans("brandSetup.found.loading")}>
                {Array.from({ length: 5 }, (_, index) => (
                  <Skeleton key={index} className={styles.skeletonRow} />
                ))}
              </div>
            ) : nothingRead ? (
              <Alert className={common.calloutMuted}>
                <Info aria-hidden />
                <AlertTitle>{trans("brandSetup.found.nothingTitle")}</AlertTitle>
                <AlertDescription>{trans("brandSetup.found.nothingBody")}</AlertDescription>
              </Alert>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>{trans("brandSetup.found.field")}</TableHead>
                    <TableHead>{trans("brandSetup.found.value")}</TableHead>
                    <TableHead>{trans("brandSetup.found.source")}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data.fields.map((entry) => (
                    <TableRow key={entry.field}>
                      <TableCell className={styles.fieldName}>
                        {trans(`brandSetup.found.fields.${entry.field}` as TranslationKey)}
                      </TableCell>
                      <TableCell className={styles.valueCell}>
                        <FoundValue entry={entry} brandName={profile.brand_name} />
                      </TableCell>
                      <TableCell>
                        {entry.kept_yours ? (
                          <Badge variant="secondary">{trans("brandSetup.found.keptYours")}</Badge>
                        ) : entry.source ? (
                          <Badge variant="outline" className={styles.source}>
                            <PlatformIcon platform={entry.source} size="sm" />
                            {platformName(entry.source)}
                          </Badge>
                        ) : (
                          <span className={common.hint}>—</span>
                        )}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
      )}

      {data?.remaining.length ? (
        <Card size="sm">
          <CardHeader>
            <CardTitle className={common.cardTitleWithIcon}>
              <ListTodo className={common.iconMuted} aria-hidden />
              {trans("brandSetup.found.leftTitle")}
            </CardTitle>
            <CardDescription>{trans("brandSetup.found.leftDescription")}</CardDescription>
          </CardHeader>
          <CardContent>
            <ul className={styles.remaining}>
              {data.remaining.map((item) => (
                <li key={item} className={common.row}>
                  <CircleDashed className={common.iconMuted} aria-hidden />
                  {trans(leftKeys[item])}
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      ) : null}

      <SetupFooter
        onBack={() => goToStep(BrandSetupStep.ConnectAccounts)}
        backLabel={trans("brandSetup.found.backToAccounts")}
        onContinue={() => void save.execute({ setup_step: BrandSetupStep.WhatWeFound })}
        disabled={!data}
        saving={save.isLoading}
        error={save.error}
      />
    </BrandSetupColumns>
  );
}

export { WhatWeFoundPage as Component };
