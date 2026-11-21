import {
  ArrowDown,
  AtSign,
  BadgeCheck,
  BellPlus,
  BookOpen,
  Building2,
  Check,
  CircleDashed,
  Globe,
  Lock,
  MessagesSquare,
  Package,
  ShieldCheck,
} from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { PlatformIcon } from "@/components/PlatformIcon";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { Platform } from "@/services/Creators/types";
import { recommendationService } from "@/services/Recommendations/recommendationService";
import type { BrandView } from "@/services/Recommendations/types";
import { wallService } from "@/services/Wall/wallService";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { timeAgo } from "@/utils/timeAgo";

import { Breadcrumb } from "../campaigns/discovery/Breadcrumb";
import { MatchBadge } from "../campaigns/discovery/DualScore";
import { compactNumber, initials } from "../campaigns/discovery/format";
import { deliverableLabel } from "../proposals/deliverables";
import styles from "./BrandViewPage.module.scss";

// The two platforms a brand can sign in with; listed even when not added.
const MAIN_PLATFORMS: Platform[] = [Platform.Instagram, Platform.YouTube];
const CAMPAIGNS_ANCHOR = "open-campaigns";

// The brand's logo, or its initials when it has none or the image can't be loaded.
function BrandMark({ name, logo }: { name: string; logo: string | null }) {
  const [broken, setBroken] = useState(false);
  return logo && !broken ? (
    <img src={logo} alt="" className={styles.logo} onError={() => setBroken(true)} />
  ) : (
    <span className={styles.logo} aria-hidden>
      {initials(name)}
    </span>
  );
}

// B16 · Brand page (creator view): who the brand is, what it sells, its open campaigns with my
// match, a track record from real deals, where to find them and whether I can ask their rules.
// Reached from one of the brand's campaigns, so the id is a campaign id.
export function BrandViewPage() {
  const { id = "" } = useParams();
  // Keyed by the id, so going from one brand to another loads the new one.
  return <BrandPageView key={id} id={id} />;
}

function BrandPageView({ id }: { id: string }) {
  const view = useApi((signal) => recommendationService.brandView(signal, id), {
    immediate: true,
  });
  const follow = useApi(
    (signal, brandId: string, on: boolean) => wallService.follow(signal, brandId, "BRAND", on),
    { onSuccess: () => void view.execute() },
  );

  if (view.errorResponse?.status === 404)
    return (
      <section className={styles.root}>
        <Card className={common.cardRoomy}>
          <CardContent className={styles.notTaking}>
            <Building2 className={common.iconLarge} aria-hidden />
            <p>{trans("brandViewPage.notTaking")}</p>
            <Link
              to={paths.dashboard.opportunities}
              className={buttonVariants({ variant: "outline" })}
            >
              {trans("brandViewPage.backToOpportunities")}
            </Link>
          </CardContent>
        </Card>
      </section>
    );
  if (view.error) return <ErrorScreen error={view.error} onRetry={() => void view.execute()} />;
  if (!view.data) return <PageLoader />;
  const b = view.data;
  const domain = hostOf(b.website_url);

  return (
    <section className={styles.root}>
      <Breadcrumb
        items={[
          { label: trans("brandViewPage.crumbOpportunities"), to: paths.dashboard.opportunities },
          { label: b.brand_name },
        ]}
      />

      <header className={styles.header}>
        <BrandMark name={b.brand_name} logo={b.logo_uri} />
        <div className={styles.identity}>
          <div className={common.rowWrap}>
            <h1 className={styles.name}>{b.brand_name}</h1>
            {b.website_verified ? (
              <Badge className={common.badgeSuccess}>
                <BadgeCheck data-icon="inline-start" aria-hidden />
                {trans("brandViewPage.verifiedDomain")}
              </Badge>
            ) : null}
          </div>
          <p className={styles.meta}>
            {[
              b.industry,
              b.city,
              b.since_year ? trans("brandViewPage.since", { year: b.since_year }) : null,
            ]
              .filter(Boolean)
              .join(" · ")}
            {domain ? (
              <>
                {" · "}
                <a
                  href={b.website_url ?? undefined}
                  target="_blank"
                  rel="noreferrer"
                  className={styles.domain}
                >
                  {domain}
                </a>
              </>
            ) : null}
          </p>
          {b.accounts.length === 0 ? (
            <p className={styles.notice}>
              <Badge variant="outline">
                <CircleDashed data-icon="inline-start" aria-hidden />
                {trans("brandViewPage.noAccounts")}
              </Badge>
              <span>
                {trans("brandViewPage.noAccountsBody")}
                {b.website_verified ? ` ${trans("brandViewPage.domainVerified")}` : ""}
              </span>
            </p>
          ) : null}
        </div>
        <div className={styles.actions}>
          <Button
            type="button"
            variant="outline"
            disabled={follow.isLoading}
            onClick={() => void follow.execute(b.brand_id, !b.wall.following)}
          >
            {follow.isLoading ? (
              <Spinner data-icon="inline-start" />
            ) : b.wall.following ? (
              <Check data-icon="inline-start" />
            ) : (
              <BellPlus data-icon="inline-start" />
            )}
            {trans(b.wall.following ? "brandViewPage.following" : "brandViewPage.follow")}
          </Button>
          <a href={`#${CAMPAIGNS_ANCHOR}`} className={buttonVariants()}>
            <ArrowDown data-icon="inline-start" />
            {trans("brandViewPage.seeCampaigns")}
          </a>
        </div>
      </header>

      <div className={styles.columns}>
        <div className={styles.column}>
          <AboutCard brand={b} />
          <CampaignsCard brand={b} />
          <ProductsCard brand={b} />
          <WallCard brand={b} />
        </div>
        <aside className={styles.column}>
          <TrackRecordCard brand={b} />
          <WhereCard brand={b} domain={domain} />
          <RulesCard brand={b} />
        </aside>
      </div>
    </section>
  );
}

// A card title with its icon.
function Section({ icon, children }: { icon: ReactNode; children: ReactNode }) {
  return (
    <CardTitle className={common.cardTitleWithIcon}>
      {icon}
      {children}
    </CardTitle>
  );
}

function AboutCard({ brand }: { brand: BrandView }) {
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <Section icon={<Building2 className={common.iconMuted} aria-hidden />}>
          {trans("brandViewPage.aboutTitle")}
        </Section>
      </CardHeader>
      <CardContent>
        <p className={brand.description ? styles.about : common.hint}>
          {brand.description ?? trans("brandViewPage.aboutEmpty")}
        </p>
      </CardContent>
    </Card>
  );
}

function CampaignsCard({ brand }: { brand: BrandView }) {
  return (
    <Card id={CAMPAIGNS_ANCHOR} className={common.cardRoomy}>
      <CardHeader>
        <CardTitle className={common.cardTitle}>{trans("brandViewPage.campaignsTitle")}</CardTitle>
        <CardDescription>{trans("brandViewPage.campaignsBody")}</CardDescription>
      </CardHeader>
      <CardContent>
        {brand.campaigns.length ? (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{trans("brandViewPage.colCampaign")}</TableHead>
                <TableHead>{trans("brandViewPage.colProduct")}</TableHead>
                <TableHead>{trans("brandViewPage.colWindow")}</TableHead>
                <TableHead className={styles.matchCell}>
                  {trans("brandViewPage.colMatch")}
                </TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {brand.campaigns.map((c) => {
                const matched = c.eligibility_status !== null;
                const ask = [
                  c.content_types.map((t) => deliverableLabel(t)).join(" + "),
                  c.max_rate_inr !== null
                    ? trans("brandViewPage.cap", { amount: formatCurrency(c.max_rate_inr) })
                    : null,
                ].filter(Boolean);
                return (
                  <TableRow key={c.id}>
                    <TableCell>
                      <span className={styles.campaignTitle}>{c.title}</span>
                      {ask.length ? (
                        <span className={styles.campaignAsk}>{ask.join(" · ")}</span>
                      ) : null}
                    </TableCell>
                    <TableCell>{c.product_name ?? "—"}</TableCell>
                    <TableCell className={common.numeric}>
                      {windowOf(c.starts_on, c.ends_on)}
                    </TableCell>
                    <TableCell className={styles.matchCell}>
                      {matched ? (
                        <MatchBadge value={c.reciprocal} />
                      ) : (
                        <span className={styles.notMatched}>
                          {c.excluded_rule
                            ? trans("brandViewPage.notEligible", {
                                reason: trans(
                                  `opportunities.feed.rules.${c.excluded_rule}` as never,
                                ),
                              })
                            : trans("brandViewPage.notScored")}
                        </span>
                      )}
                    </TableCell>
                    <TableCell className={styles.actionCell}>
                      {matched ? (
                        <Link
                          to={paths.dashboard.opportunityDetail(c.id)}
                          className={buttonVariants({ variant: "outline", size: "sm" })}
                        >
                          {trans("brandViewPage.open")}
                        </Link>
                      ) : c.excluded_rule ? (
                        <Link
                          to={`${paths.dashboard.opportunities}#left-out`}
                          className={buttonVariants({ variant: "ghost", size: "sm" })}
                        >
                          {trans("brandViewPage.why")}
                        </Link>
                      ) : null}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        ) : (
          <p className={common.hint}>{trans("brandViewPage.campaignsEmpty")}</p>
        )}
      </CardContent>
    </Card>
  );
}

function ProductsCard({ brand }: { brand: BrandView }) {
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <Section icon={<Package className={common.iconMuted} aria-hidden />}>
          {trans("brandViewPage.productsTitle")}
        </Section>
        <CardDescription>{trans("brandViewPage.productsBody")}</CardDescription>
      </CardHeader>
      <CardContent>
        {brand.products.length ? (
          <ul className={styles.list}>
            {brand.products.map((p) => (
              <li key={p.id} className={styles.product}>
                <span className={styles.productMark} aria-hidden>
                  <Package className={common.iconSmall} />
                </span>
                <span className={styles.productName}>{p.name}</span>
                <span className={common.numeric}>
                  {p.price_inr !== null ? formatCurrency(p.price_inr) : ""}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className={common.hint}>{trans("brandViewPage.productsEmpty")}</p>
        )}
      </CardContent>
    </Card>
  );
}

function WallCard({ brand }: { brand: BrandView }) {
  const w = brand.wall;
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <Section icon={<MessagesSquare className={common.iconMuted} aria-hidden />}>
          {trans("brandViewPage.wallTitle")}
        </Section>
        <CardDescription>
          {w.following
            ? trans("brandViewPage.wallFollowing", { followers: w.followers, posts: w.posts })
            : trans("brandViewPage.wallFollow", { brand: brand.brand_name })}
        </CardDescription>
      </CardHeader>
      <CardContent>
        {w.recent.length ? (
          <ul className={styles.list}>
            {w.recent.map((p) => (
              <li key={p.id} className={styles.post}>
                <span className={common.rowWrap}>
                  <Badge className={common.badgeDestructive}>
                    {trans(`wall.kinds.${p.post_kind}` as never)}
                  </Badge>
                  <span className={common.hint}>
                    {trans("brandViewPage.wallMeta", {
                      when: timeAgo(p.created_at),
                      comments: p.reply_count,
                      reactions: p.reaction_count,
                    })}
                  </span>
                </span>
                <Link to={paths.dashboard.wallPost(p.id)} className={styles.postBody}>
                  {p.body}
                </Link>
              </li>
            ))}
          </ul>
        ) : (
          <p className={common.hint}>{trans("brandViewPage.wallEmpty")}</p>
        )}
      </CardContent>
    </Card>
  );
}

function TrackRecordCard({ brand }: { brand: BrandView }) {
  const t = brand.track_record;
  const unknown = trans("brandViewPage.trackUnknown");
  const rows: [string, string][] = [
    [
      trans("brandViewPage.trackCompleted"),
      trans("brandViewPage.trackCompletedValue", { n: t.completed }),
    ],
    [
      trans("brandViewPage.trackPays"),
      t.pays_within_days !== null
        ? trans("brandViewPage.trackPaysValue", { days: Math.round(t.pays_within_days) })
        : unknown,
    ],
    [
      trans("brandViewPage.trackRating"),
      t.rating !== null
        ? trans("brandViewPage.trackRatingValue", { rating: t.rating, n: t.rated_by })
        : unknown,
    ],
    [
      trans("brandViewPage.trackReplies"),
      t.reply_hours !== null
        ? trans("brandViewPage.trackRepliesValue", { hours: Math.round(t.reply_hours) })
        : unknown,
    ],
  ];
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <Section icon={<ShieldCheck className={common.iconMuted} aria-hidden />}>
          {trans("brandViewPage.trackTitle")}
        </Section>
      </CardHeader>
      <CardContent className={common.stack}>
        {t.completed === 0 ? (
          <p className={styles.trackNone}>{trans("brandViewPage.trackNone")}</p>
        ) : null}
        <dl className={styles.facts}>
          {rows.map(([label, value]) => (
            <div key={label} className={styles.fact}>
              <dt className={styles.factLabel}>{label}</dt>
              <dd className={styles.factValue}>{value}</dd>
            </div>
          ))}
        </dl>
        <p className={common.hint}>
          {trans("brandViewPage.trackNote")}
          {brand.payment_terms_days
            ? ` ${trans("brandViewPage.trackTerms", { days: brand.payment_terms_days })}`
            : ""}
        </p>
      </CardContent>
    </Card>
  );
}

function WhereCard({ brand, domain }: { brand: BrandView; domain: string | null }) {
  const known = new Set<string>(Object.values(Platform));
  const extra = brand.accounts
    .map((a) => a.platform)
    .filter((p): p is Platform => known.has(p) && !MAIN_PLATFORMS.includes(p as Platform));
  const platforms = [...MAIN_PLATFORMS, ...new Set(extra)];
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <Section icon={<AtSign className={common.iconMuted} aria-hidden />}>
          {trans("brandViewPage.findTitle")}
        </Section>
      </CardHeader>
      <CardContent className={common.stack}>
        <ul className={styles.list}>
          {platforms.map((platform) => {
            const account = brand.accounts.find((a) => a.platform === platform);
            return (
              <li key={platform} className={styles.account}>
                <PlatformIcon platform={platform} variant="tile" size="sm" />
                {account ? (
                  <a
                    href={account.profile_url ?? undefined}
                    target="_blank"
                    rel="noreferrer"
                    className={styles.accountName}
                  >
                    {account.handle ? `@${account.handle.replace(/^@/, "")}` : platform}
                  </a>
                ) : (
                  <span className={styles.accountMissing}>
                    {trans(`creatorSetup.platforms.${platform.toLowerCase()}` as never)}
                  </span>
                )}
                <span className={styles.accountState}>
                  {account ? (
                    <>
                      {account.followers !== null
                        ? trans("brandViewPage.followers", {
                            n: compactNumber(account.followers),
                          })
                        : null}
                      {account.verified ? (
                        <BadgeCheck
                          className={common.iconSuccess}
                          role="img"
                          aria-label={trans("brandViewPage.signedIn")}
                        />
                      ) : null}
                    </>
                  ) : (
                    trans("brandViewPage.notAdded")
                  )}
                </span>
              </li>
            );
          })}
          {domain ? (
            <li className={styles.account}>
              <span className={styles.globe} aria-hidden>
                <Globe className={common.iconSmall} />
              </span>
              <a
                href={brand.website_url ?? undefined}
                target="_blank"
                rel="noreferrer"
                className={styles.accountName}
              >
                {domain}
              </a>
              <span className={styles.accountState}>
                {brand.website_verified ? (
                  <Badge className={common.badgeSuccess}>
                    <BadgeCheck data-icon="inline-start" aria-hidden />
                    {trans("brandViewPage.verifiedDomain")}
                  </Badge>
                ) : null}
              </span>
            </li>
          ) : null}
        </ul>
        <p className={common.hint}>{trans("brandViewPage.findNote")}</p>
      </CardContent>
    </Card>
  );
}

function RulesCard({ brand }: { brand: BrandView }) {
  const docs = brand.documents;
  const summary = {
    docs:
      docs.length === 1 ? docs[0].filename : trans("brandViewPage.rulesDocs", { n: docs.length }),
    pages: docs.reduce((sum, d) => sum + (d.page_count ?? 0), 0),
  };
  const askId = docs.length ? brand.ask_campaign_id : null;
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <Section
          icon={
            askId || !docs.length ? (
              <BookOpen className={common.iconMuted} aria-hidden />
            ) : (
              <Lock className={common.iconMuted} aria-hidden />
            )
          }
        >
          {trans("brandViewPage.rulesTitle")}
        </Section>
      </CardHeader>
      <CardContent className={common.stack}>
        <p className={styles.rulesBody}>
          {!docs.length
            ? trans("brandViewPage.rulesNone")
            : askId
              ? trans("brandViewPage.rulesBody", summary)
              : trans("brandViewPage.rulesLocked", summary)}
        </p>
        {askId ? (
          <Link
            to={paths.dashboard.opportunityKnowledge(askId)}
            className={mergeClassProp(buttonVariants({ variant: "outline" }), styles.askButton)}
          >
            <BookOpen data-icon="inline-start" />
            {trans("brandViewPage.rulesAsk")}
          </Link>
        ) : null}
      </CardContent>
    </Card>
  );
}

function hostOf(url: string | null): string | null {
  if (!url) return null;
  try {
    return new URL(url.includes("://") ? url : `https://${url}`).hostname.replace(/^www\./, "");
  } catch {
    return null;
  }
}

function windowOf(start: string | null, end: string | null): string {
  const fmt = (iso: string) =>
    new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });
  if (start && end) return `${fmt(start)} – ${fmt(end)}`;
  return start ? fmt(start) : end ? fmt(end) : "—";
}

export { BrandViewPage as Component };
