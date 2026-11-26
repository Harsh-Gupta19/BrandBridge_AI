import {
  ArrowRight,
  Check,
  CircleUser,
  FileText,
  ListFilter,
  MessageCircle,
  Scale,
  Send,
} from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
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
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Toggle } from "@/components/ui/toggle";
import { languageLabel } from "@/features/creators/setup/catalog";
import { trans } from "@/i18n";
import type { WallResponses } from "@/services/Wall/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { timeAgo } from "@/utils/timeAgo";

import { MatchBadge } from "../campaigns/discovery/DualScore";
import { initials } from "../campaigns/discovery/format";
import styles from "./ResponsesCard.module.scss";

type Filter = "all" | "applied" | "commented";
/** The match a brand reads as a good fit (the same line the API uses for "strong"). */
const GOOD_FIT = 0.7;

// F04 · Responses to my open call: the creators who applied to the linked campaign or
// commented on the post, with the stored match for that campaign. Read only: nothing here
// is recalculated from Wall activity.
export function ResponsesCard({ responses: r }: { responses: WallResponses | undefined }) {
  const [filter, setFilter] = useState<Filter>("all");
  const [goodOnly, setGoodOnly] = useState(false);
  const rows = (r?.items ?? [])
    .filter((x) => (filter === "applied" ? x.applied : filter === "commented" ? !x.applied : true))
    .filter((x) => !goodOnly || (x.match ?? 0) >= GOOD_FIT);
  const count = (f: Filter) =>
    !r ? 0 : f === "all" ? r.items.length : f === "applied" ? r.applied : r.commented_only;

  return (
    <Card className={common.cardRoomy}>
      <CardHeader className={styles.head}>
        <div className={common.stackTight}>
          <CardTitle className={common.cardTitle}>{trans("wall.responses.title")}</CardTitle>
          <CardDescription>{trans("wall.responses.body")}</CardDescription>
        </div>
        <Link to={paths.dashboard.proposals} className={buttonVariants({ variant: "outline" })}>
          <ArrowRight data-icon="inline-start" />
          {trans("wall.responses.openProposals")}
        </Link>
      </CardHeader>
      <CardContent className={common.stack}>
        {!r ? (
          <Skeleton className={styles.loading} />
        ) : (
          <>
            <div className={styles.toolbar}>
              <Tabs value={filter} onValueChange={(value) => setFilter(value as Filter)}>
                <TabsList>
                  {(["all", "applied", "commented"] as const).map((f) => (
                    <TabsTrigger key={f} value={f}>
                      {trans(`wall.responses.filter.${f}`)}
                      <span className={styles.tabCount}>{count(f)}</span>
                    </TabsTrigger>
                  ))}
                </TabsList>
              </Tabs>
              <Toggle
                variant="outline"
                size="sm"
                pressed={goodOnly}
                onPressedChange={setGoodOnly}
                className={styles.goodToggle}
              >
                <ListFilter aria-hidden />
                {trans("wall.responses.goodOnly")}
              </Toggle>
            </div>
            {rows.length ? (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>{trans("wall.responses.columns.creator")}</TableHead>
                    <TableHead>{trans("wall.responses.columns.response")}</TableHead>
                    <TableHead className={styles.matchHead}>
                      {trans("wall.responses.columns.match")}
                    </TableHead>
                    <TableHead>{trans("wall.responses.columns.latest")}</TableHead>
                    <TableHead>
                      <span className={styles.srOnly}>
                        {trans("wall.responses.columns.actions")}
                      </span>
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rows.map((x) => (
                    <TableRow
                      key={x.creator_id}
                      className={mergeClassProp(!x.applied && styles.rowToInvite)}
                    >
                      <TableCell>
                        <span className={styles.creator}>
                          <span className={styles.avatar} aria-hidden>
                            {initials(x.name)}
                          </span>
                          <span className={common.textColumn}>
                            <strong>{x.name}</strong>
                            <span className={common.hint}>
                              {[x.city, x.languages.map(languageLabel).join(", ")]
                                .filter(Boolean)
                                .join(" · ")}
                            </span>
                          </span>
                        </span>
                      </TableCell>
                      <TableCell>
                        <span className={styles.response}>
                          {x.applied ? (
                            <Badge className={common.badgeSuccess}>
                              <Check data-icon="inline-start" />
                              {trans("wall.thread.applied")}
                            </Badge>
                          ) : null}
                          {x.commented ? (
                            <Badge variant="secondary">
                              <MessageCircle data-icon="inline-start" />
                              {trans("wall.responses.commented")}
                            </Badge>
                          ) : null}
                        </span>
                      </TableCell>
                      <TableCell>
                        {x.match !== null ? (
                          <span className={common.row}>
                            <MatchBadge value={x.match} />
                            {x.match >= GOOD_FIT ? (
                              <Badge className={common.badgeSuccess}>
                                {trans("wall.responses.goodFit")}
                              </Badge>
                            ) : null}
                          </span>
                        ) : (
                          <span className={common.hint}>{trans("wall.responses.noMatch")}</span>
                        )}
                      </TableCell>
                      <TableCell className={common.hint}>{timeAgo(x.latest_at)}</TableCell>
                      <TableCell>
                        <span className={styles.rowActions}>
                          {x.proposal_id ? (
                            <Link
                              to={paths.dashboard.proposalDetail(x.proposal_id)}
                              className={buttonVariants({ variant: "outline", size: "sm" })}
                            >
                              <FileText data-icon="inline-start" />
                              {trans("wall.responses.viewProposal")}
                            </Link>
                          ) : r.campaign_id && !x.is_me ? (
                            <Link
                              to={paths.dashboard.campaignInvite(r.campaign_id, [x.creator_id])}
                              className={buttonVariants({ size: "sm" })}
                            >
                              <Send data-icon="inline-start" />
                              {trans("wall.responses.invite")}
                            </Link>
                          ) : null}
                          <Link
                            to={
                              r.campaign_id
                                ? paths.dashboard.creatorDetailFor(x.creator_id, r.campaign_id)
                                : paths.dashboard.creatorDetail(x.creator_id)
                            }
                            className={buttonVariants({ variant: "ghost", size: "sm" })}
                          >
                            <CircleUser data-icon="inline-start" />
                            {trans("wall.responses.profile")}
                          </Link>
                        </span>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            ) : (
              <p className={mergeClassProp(common.mutedText, styles.empty)}>
                {trans(r.items.length ? "wall.responses.emptyFilter" : "wall.responses.empty")}
              </p>
            )}
            <p className={mergeClassProp(common.hint, styles.note)}>
              <Scale className={common.iconSmall} aria-hidden />
              {trans("wall.responses.note")}
            </p>
          </>
        )}
      </CardContent>
    </Card>
  );
}
