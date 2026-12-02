import { CircleDashed, IndianRupee, Megaphone, MoreHorizontal, Plus, Search, Upload, Users } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PagePlaceholder } from "@/components/PagePlaceholder";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty";
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/components/ui/input-group";
import { Progress } from "@/components/ui/progress";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useAuthStore } from "@/features/auth/authStore";
import { campaignAbilities, useCampaignActions } from "@/features/campaigns/CampaignActions";
import {
  campaignAction,
  campaignWindow,
  CLOSED_STATUSES,
  DRAFT_STATUSES,
  LIVE_STATUSES,
  statusClass,
  statusLabel,
  storeImportedBrief,
} from "@/features/campaigns/campaignDisplay";
import { isMatchingV2Enabled } from "@/features/matching/flags";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import { CampaignStatus, type CampaignSummary } from "@/services/Campaigns/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./CampaignsPage.module.scss";

type Tab = "all" | "live" | "drafts" | "closed";
type Sort = "newest" | "oldest" | "name" | "budget";

const TABS: Record<Tab, CampaignStatus[] | null> = {
  all: null,
  live: LIVE_STATUSES,
  drafts: DRAFT_STATUSES,
  closed: CLOSED_STATUSES,
};

/** "All" leaves archived campaigns out; they stay under "Closed". */
const inTab = (tab: Tab, status: CampaignStatus) =>
  TABS[tab] ? TABS[tab]!.includes(status) : status !== CampaignStatus.Archived;

const ALL_PRODUCTS = "all";

const SORTS: Record<Sort, (a: CampaignSummary, b: CampaignSummary) => number> = {
  newest: (a, b) => b.updated_at.localeCompare(a.updated_at),
  oldest: (a, b) => a.updated_at.localeCompare(b.updated_at),
  name: (a, b) => a.title.localeCompare(b.title),
  budget: (a, b) => (b.budget_max ?? 0) - (a.budget_max ?? 0),
};

/** "₹51,500 of ₹3,00,000" with a bar; "— of ₹1,20,000" before anything is committed. */
function BudgetUsed({ campaign }: { campaign: CampaignSummary }) {
  if (campaign.budget_max == null) return <span className={common.mutedText}>{trans("campaign.list.noBudget")}</span>;
  const used = campaign.committed_spend_inr;
  return (
    <span className={styles.budget}>
      <span className={styles.budgetText}>
        {trans("campaign.list.budgetOf", {
          used: used ? formatCurrency(used) : "—",
          total: formatCurrency(campaign.budget_max),
        })}
      </span>
      <Progress
        value={Math.min(100, (used / campaign.budget_max) * 100)}
        className={styles.budgetBar}
        aria-label={trans("campaign.list.columns.budgetUsed")}
      />
    </span>
  );
}

/** A row's "⋯" menu: the campaign page, left out (E03), Duplicate, Close and Archive. */
function RowMenu({ campaign, onChanged }: { campaign: CampaignSummary; onChanged: () => void }) {
  const { navigateTo } = useAppNavigate();
  const actions = useCampaignActions(campaign, onChanged);
  const can = campaignAbilities(campaign.status);
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger
          className={buttonVariants({ variant: "ghost", size: "icon-sm" })}
          aria-label={trans("campaign.list.menu", { title: campaign.title })}
          disabled={actions.busy}
        >
          <MoreHorizontal />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem onSelect={() => navigateTo(paths.dashboard.campaignDetail(campaign.id))}>
            {trans("campaign.list.viewCampaign")}
          </DropdownMenuItem>
          {isMatchingV2Enabled() && LIVE_STATUSES.includes(campaign.status) && (
            <DropdownMenuItem onSelect={() => navigateTo(paths.dashboard.campaignExclusions(campaign.id))}>
              {trans("matching.exclusions.title")}
            </DropdownMenuItem>
          )}
          <DropdownMenuItem onSelect={actions.duplicate}>{trans("campaign.list.duplicate")}</DropdownMenuItem>
          {can.close || can.archive ? <DropdownMenuSeparator /> : null}
          {can.close ? (
            <DropdownMenuItem variant="destructive" onSelect={actions.askClose}>
              {trans("campaign.list.close")}
            </DropdownMenuItem>
          ) : null}
          {can.archive ? (
            <DropdownMenuItem onSelect={actions.askArchive}>{trans("campaign.list.archive")}</DropdownMenuItem>
          ) : null}
        </DropdownMenuContent>
      </DropdownMenu>
      {actions.dialog}
    </>
  );
}

function BrandCampaigns() {
  const { navigateTo } = useAppNavigate();
  const fileRef = useRef<HTMLInputElement>(null);
  const [tab, setTab] = useState<Tab>("all");
  const [query, setQuery] = useState("");
  const [product, setProduct] = useState(ALL_PRODUCTS);
  const [sort, setSort] = useState<Sort>("newest");
  const list = useApi((signal) => campaignService.listMine(signal), { immediate: true });

  const all = useMemo(() => list.data ?? [], [list.data]);
  const products = useMemo(
    () => [...new Set(all.map((campaign) => campaign.product_name).filter((name): name is string => Boolean(name)))],
    [all],
  );
  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return all
      .filter(
        (campaign) =>
          inTab(tab, campaign.status) &&
          (product === ALL_PRODUCTS || campaign.product_name === product) &&
          (!q ||
            campaign.title.toLowerCase().includes(q) ||
            (campaign.product_name ?? "").toLowerCase().includes(q)),
      )
      .sort(SORTS[sort]);
  }, [all, tab, product, query, sort]);
  const count = (key: Tab) => all.filter((campaign) => inTab(key, campaign.status)).length;

  const importBrief = async (file: File | undefined) => {
    if (!file) return;
    if (!/\.(txt|md)$/i.test(file.name) && !file.type.startsWith("text/")) {
      toast.error(trans("campaign.list.importNotText"));
      return;
    }
    storeImportedBrief((await file.text()).slice(0, 4000));
    navigateTo(paths.dashboard.newCampaign.root);
  };

  if (list.error) return <ErrorScreen error={list.error} onRetry={() => void list.execute()} />;

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <h1 className={common.pageTitle}>{trans("campaign.list.title")}</h1>
          <p className={common.pageDescription}>{trans("campaign.list.description")}</p>
        </div>
        <div className={common.rowWrap}>
          <Button type="button" variant="outline" size="lg" onClick={() => fileRef.current?.click()}>
            <Upload data-icon="inline-start" />
            {trans("campaign.list.importBrief")}
          </Button>
          <input
            ref={fileRef}
            type="file"
            accept=".txt,.md,text/plain,text/markdown"
            className={common.srOnly}
            aria-label={trans("campaign.list.importBrief")}
            onChange={(event) => {
              void importBrief(event.target.files?.[0]);
              event.target.value = "";
            }}
          />
          <Link to={paths.dashboard.newCampaign.root} className={buttonVariants({ size: "lg" })}>
            <Plus data-icon="inline-start" />
            {trans("campaign.list.newCampaign")}
          </Link>
        </div>
      </header>

      {list.data && !list.data.length ? (
        <Card>
          <CardContent>
            <Empty>
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <Megaphone />
                </EmptyMedia>
                <EmptyTitle>{trans("campaign.list.emptyTitle")}</EmptyTitle>
                <EmptyDescription>{trans("campaign.list.emptyBody")}</EmptyDescription>
              </EmptyHeader>
              <EmptyContent>
                <Link to={paths.dashboard.newCampaign.root} className={buttonVariants()}>
                  <Plus data-icon="inline-start" />
                  {trans("campaign.list.newCampaign")}
                </Link>
              </EmptyContent>
            </Empty>
          </CardContent>
        </Card>
      ) : (
        <Card className={styles.tableCard}>
          <CardContent className={styles.toolbar}>
            <Tabs value={tab} onValueChange={(value) => setTab(value as Tab)}>
              <TabsList>
                {(Object.keys(TABS) as Tab[]).map((key) => (
                  <TabsTrigger key={key} value={key}>
                    {trans(`campaign.list.tabs.${key}`)}
                    <span className={styles.tabCount}>{list.data ? count(key) : ""}</span>
                  </TabsTrigger>
                ))}
              </TabsList>
            </Tabs>
            <div className={styles.filters}>
              <InputGroup className={styles.search}>
                <InputGroupAddon>
                  <Search aria-hidden />
                </InputGroupAddon>
                <InputGroupInput
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder={trans("campaign.list.search")}
                  aria-label={trans("campaign.list.search")}
                />
              </InputGroup>
              <Select value={product} onValueChange={setProduct}>
                <SelectTrigger className={styles.filterSelect} aria-label={trans("campaign.list.productFilter")}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={ALL_PRODUCTS}>{trans("campaign.list.productAll")}</SelectItem>
                  {products.map((name) => (
                    <SelectItem key={name} value={name}>
                      {name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <Select value={sort} onValueChange={(value) => setSort(value as Sort)}>
                <SelectTrigger className={styles.filterSelect} aria-label={trans("campaign.list.sortLabel")}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {(Object.keys(SORTS) as Sort[]).map((key) => (
                    <SelectItem key={key} value={key}>
                      {trans(`campaign.list.sort.${key}`)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </CardContent>

          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{trans("campaign.list.columns.campaign")}</TableHead>
                <TableHead>{trans("campaign.list.columns.state")}</TableHead>
                <TableHead className={styles.number}>{trans("campaign.list.columns.matched")}</TableHead>
                <TableHead className={styles.number}>{trans("campaign.list.columns.invited")}</TableHead>
                <TableHead className={styles.number}>{trans("campaign.list.columns.signed")}</TableHead>
                <TableHead>{trans("campaign.list.columns.window")}</TableHead>
                <TableHead>{trans("campaign.list.columns.budgetUsed")}</TableHead>
                <TableHead className={common.srOnly}>{trans("campaign.list.open")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {!list.data
                ? Array.from({ length: 3 }, (_, index) => (
                    <TableRow key={index}>
                      <TableCell colSpan={8}>
                        <Skeleton className={styles.skeleton} />
                      </TableCell>
                    </TableRow>
                  ))
                : rows.map((campaign) => {
                    const action = campaignAction(campaign);
                    const drafted = DRAFT_STATUSES.includes(campaign.status);
                    return (
                      <TableRow key={campaign.id}>
                        <TableCell>
                          <span className={common.textColumn}>
                            <Link
                              to={drafted ? action.path : paths.dashboard.campaignDetail(campaign.id)}
                              className={styles.title}
                            >
                              {campaign.title || "—"}
                            </Link>
                            {campaign.product_name ? (
                              <span className={common.hint}>{campaign.product_name}</span>
                            ) : null}
                          </span>
                        </TableCell>
                        <TableCell>
                          <Badge
                            variant={statusClass(campaign.status) ? "default" : "secondary"}
                            className={statusClass(campaign.status)}
                          >
                            {statusLabel(campaign.status)}
                          </Badge>
                        </TableCell>
                        <TableCell className={mergeClassProp(styles.number, common.numeric)}>
                          {campaign.discovery_running ? (
                            <span className={styles.finding}>
                              <Spinner />
                              {trans("campaign.list.finding")}
                            </span>
                          ) : drafted ? (
                            "—"
                          ) : isMatchingV2Enabled() && LIVE_STATUSES.includes(campaign.status) ? (
                            <Link to={paths.dashboard.campaignRecommendations(campaign.id)} className={common.link}>
                              {campaign.matched}
                            </Link>
                          ) : (
                            campaign.matched
                          )}
                        </TableCell>
                        <TableCell className={mergeClassProp(styles.number, common.numeric)}>
                          {drafted ? "—" : campaign.invited}
                        </TableCell>
                        <TableCell className={mergeClassProp(styles.number, common.numeric)}>
                          {drafted ? "—" : campaign.signed}
                        </TableCell>
                        <TableCell className={styles.nowrap}>{campaignWindow(campaign)}</TableCell>
                        <TableCell>
                          <BudgetUsed campaign={campaign} />
                        </TableCell>
                        <TableCell className={styles.actionsCell}>
                          <span className={styles.actions}>
                            <Link
                              to={action.path}
                              className={buttonVariants({ variant: action.quiet ? "ghost" : "outline", size: "sm" })}
                            >
                              {action.label}
                            </Link>
                            <RowMenu campaign={campaign} onChanged={() => void list.execute()} />
                          </span>
                        </TableCell>
                      </TableRow>
                    );
                  })}
            </TableBody>
          </Table>
          {list.data && !rows.length ? (
            <p className={mergeClassProp(common.mutedText, styles.emptyTab)}>
              {tab === "drafts" ? trans("campaign.list.noDrafts") : trans("campaign.list.emptyTab")}
            </p>
          ) : null}
          <div className={styles.tableFoot}>
            <span>{trans("campaign.list.footer", { count: rows.length })}</span>
            <span>{trans("campaign.list.page", { page: 1, pages: 1 })}</span>
          </div>
        </Card>
      )}

      <div className={styles.explainers}>
        {[
          { icon: Users, title: "campaign.list.explain.matchedTitle", body: "campaign.list.explain.matchedBody" },
          { icon: CircleDashed, title: "campaign.list.explain.draftTitle", body: "campaign.list.explain.draftBody" },
          { icon: IndianRupee, title: "campaign.list.explain.budgetTitle", body: "campaign.list.explain.budgetBody" },
        ].map(({ icon: Icon, title, body }) => (
          <Card key={title} size="sm">
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Icon className={common.iconMuted} aria-hidden />
                {trans(title as "campaign.list.explain.matchedTitle")}
              </CardTitle>
              <CardDescription>{trans(body as "campaign.list.explain.matchedBody")}</CardDescription>
            </CardHeader>
          </Card>
        ))}
      </div>
    </section>
  );
}

// D06 · Campaigns for a brand. Other roles see the campaign browser placeholder (B11 later).
export function CampaignsPage() {
  const activeRole = useAuthStore((state) => state.activeRole);
  if (activeRole === "BRAND") return <BrandCampaigns />;
  return (
    <PagePlaceholder
      className={styles.root}
      title={trans("pages.campaigns.title")}
      description={trans("pages.campaigns.description")}
    />
  );
}

export { CampaignsPage as Component };
