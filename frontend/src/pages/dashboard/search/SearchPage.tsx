import { ChevronDown, Search, SearchX, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PlatformIcon } from "@/components/PlatformIcon";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useAuthStore } from "@/features/auth/authStore";
import { Highlight } from "@/features/search/Highlight";
import {
  hitLink,
  kindIcon,
  kindOrder,
  queryWords,
  rememberSearch,
  splitTags,
} from "@/features/search/searchHits";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import type { Platform } from "@/services/Creators/types";
import { searchService, type SearchHit, type SearchKind } from "@/services/Search/searchService";
import common from "@/common.module.scss";

import { Breadcrumb } from "../campaigns/discovery/Breadcrumb";

import styles from "./SearchPage.module.scss";

const MIN_QUERY = 2;
const PER_GROUP = 20; // the API's largest page per group
const PAGE = 8;
const ALL = "all";
const MAX_CATEGORIES = 8;

type Sort = "best" | "name";

// A comma list from the URL (filters live in the URL so a search can be shared).
function listParam(params: URLSearchParams, key: string): string[] {
  return (params.get(key) ?? "").split(",").filter(Boolean);
}

// How many hits carry each value, most common first.
function countBy(hits: SearchHit[], values: (hit: SearchHit) => string[]): [string, number][] {
  const counts = new Map<string, number>();
  for (const hit of hits) {
    for (const v of new Set(values(hit))) counts.set(v, (counts.get(v) ?? 0) + 1);
  }
  return [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
}

// A05 · Search results: tabs per type, filters from what the hits carry, one row per result.
export function SearchPage() {
  const [params, setParams] = useSearchParams();
  const q = (params.get("q") ?? "").trim();
  const role = useAuthStore((state) => state.activeRole);
  const order = useMemo(() => kindOrder(role), [role]);
  const [draft, setDraft] = useState(q);
  const [shown, setShown] = useState(PAGE);

  const types = listParam(params, "types").filter((t): t is SearchKind =>
    order.includes(t as SearchKind),
  );
  const categories = listParam(params, "category");
  const platforms = listParam(params, "platform");
  const matches = listParam(params, "match");
  const sort: Sort = params.get("sort") === "name" ? "name" : "best";
  const filtered = categories.length + platforms.length + matches.length + types.length > 0;

  const results = useApi((signal, query: string) =>
    searchService.search(signal, query, undefined, PER_GROUP),
  );
  const { execute, reset } = results;
  useEffect(() => {
    setDraft(q);
    if (q.length >= MIN_QUERY) {
      rememberSearch(q);
      void execute(q);
    } else reset();
  }, [execute, q, reset]);

  // Any change of query, tab, filter or sort starts again from the first page.
  const paramKey = params.toString();
  useEffect(() => setShown(PAGE), [paramKey]);

  // Writes URL parameters (empty removes one) and keeps the others.
  const update = (changes: Record<string, string | string[] | null>) => {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(changes)) {
      const text = Array.isArray(value) ? value.join(",") : value;
      if (text) next.set(key, text);
      else next.delete(key);
    }
    setParams(next, { replace: true });
  };

  const toggle = (key: string, list: string[], value: string) =>
    update({ [key]: list.includes(value) ? list.filter((v) => v !== value) : [...list, value] });

  const data = results.data?.query === q ? results.data : undefined;
  const byKind = order.map((kind) => [kind, data?.groups[kind] ?? []] as const);
  const total = byKind.reduce((n, [, hits]) => n + hits.length, 0);
  const inTypes = byKind
    .filter(([kind]) => !types.length || types.includes(kind))
    .flatMap(([, hits]) => hits);

  const categoryCounts = countBy(inTypes, (h) => splitTags(h).categories).slice(0, MAX_CATEGORIES);
  const platformCounts = countBy(inTypes, (h) => splitTags(h).platforms);
  const matchCounts = countBy(inTypes, (h) => [h.reason]);

  const visible = inTypes.filter((hit) => {
    const tags = splitTags(hit);
    return (
      (!categories.length || tags.categories.some((c) => categories.includes(c))) &&
      (!platforms.length || tags.platforms.some((p) => platforms.includes(p))) &&
      (!matches.length || matches.includes(hit.reason))
    );
  });
  const sorted =
    sort === "name" ? [...visible].sort((a, b) => a.title.localeCompare(b.title)) : visible;
  const page = sorted.slice(0, shown);
  const words = queryWords(q);
  const tab = types.length === 1 ? types[0] : ALL;

  const clearFilters = () => update({ category: null, platform: null, match: null, types: null });

  // One checkbox row in the filter column: box, label, count.
  const option = (key: string, list: string[], value: string, label: string, count: number) => {
    const id = `filter-${key}-${value}`;
    return (
      <div key={id} className={styles.filterOption}>
        <Checkbox
          id={id}
          checked={list.includes(value)}
          onCheckedChange={() => toggle(key, list, value)}
        />
        <Label htmlFor={id} className={styles.filterLabel}>
          {label}
        </Label>
        <span className={styles.filterCount}>{count}</span>
      </div>
    );
  };

  return (
    <section className={styles.root}>
      <Breadcrumb
        items={[
          { label: trans("searchPage.home"), to: paths.dashboard.home },
          { label: trans("searchPage.title") },
        ]}
      />
      <header className={common.pageHeader}>
        <h1 className={common.pageTitle}>{trans("searchPage.title")}</h1>
        <p className={common.pageDescription}>
          {role === "CREATOR"
            ? trans("searchPage.descriptionCreator")
            : trans("searchPage.descriptionBrand")}
        </p>
      </header>

      <div className={styles.toolbar}>
        <form
          className={styles.searchBox}
          role="search"
          onSubmit={(event) => {
            event.preventDefault();
            if (draft.trim().length >= MIN_QUERY) update({ q: draft.trim() });
          }}
        >
          <Search className={styles.searchIcon} aria-hidden />
          <input
            className={styles.searchInput}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            placeholder={trans("searchPage.placeholder")}
            aria-label={trans("searchPage.title")}
            maxLength={200}
            autoFocus
          />
          {draft ? (
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label={trans("searchPage.clear")}
              onClick={() => {
                setDraft("");
                update({ q: null });
              }}
            >
              <X />
            </Button>
          ) : null}
        </form>
        <Select
          value={sort}
          onValueChange={(value) => update({ sort: value === "name" ? value : null })}
        >
          <SelectTrigger className={styles.sort} aria-label={trans("searchPage.sort")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {(["best", "name"] as const).map((s) => (
              <SelectItem key={s} value={s}>
                {trans(`searchPage.sorts.${s}`)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      {results.error ? (
        <ErrorScreen error={results.error} onRetry={() => void execute(q)} />
      ) : q.length < MIN_QUERY ? (
        <Empty className={styles.empty}>
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <Search />
            </EmptyMedia>
            <EmptyTitle>{trans("searchPage.startTitle")}</EmptyTitle>
            <EmptyDescription>{trans("searchPage.startText")}</EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : !data ? (
        <div className={styles.loading}>
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className={styles.skeletonRow} />
          ))}
        </div>
      ) : total === 0 ? (
        <Empty className={styles.empty}>
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <SearchX />
            </EmptyMedia>
            <EmptyTitle>{trans("searchPage.noneTitle", { q })}</EmptyTitle>
            <EmptyDescription>{trans("searchPage.noneText")}</EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : (
        <>
          <Tabs
            value={tab}
            onValueChange={(value) => update({ types: value === ALL ? null : value })}
          >
            <TabsList aria-label={trans("searchPage.tabs")}>
              <TabsTrigger value={ALL}>
                {trans("searchPage.all")}
                <span className={styles.tabCount}>{total}</span>
              </TabsTrigger>
              {byKind.map(([kind, hits]) => (
                <TabsTrigger key={kind} value={kind}>
                  {trans(`search.groups.${kind}`)}
                  <span className={styles.tabCount}>{hits.length}</span>
                </TabsTrigger>
              ))}
            </TabsList>
          </Tabs>

          <div className={styles.layout}>
            <aside className={styles.filters} aria-label={trans("searchPage.filters")}>
              <div className={styles.filterGroup}>
                <p className={common.eyebrow}>{trans("searchPage.type")}</p>
                {byKind.map(([kind, hits]) =>
                  option("types", types, kind, trans(`search.groups.${kind}`), hits.length),
                )}
              </div>

              {matchCounts.length > 1 || matches.length ? (
                <div className={styles.filterGroup}>
                  <p className={common.eyebrow}>{trans("searchPage.match")}</p>
                  {matchCounts.map(([value, count]) =>
                    option(
                      "match",
                      matches,
                      value,
                      value === "name"
                        ? trans("searchPage.matchName")
                        : trans("searchPage.matchSimilar"),
                      count,
                    ),
                  )}
                </div>
              ) : null}

              {categoryCounts.length ? (
                <div className={styles.filterGroup}>
                  <p className={common.eyebrow}>{trans("searchPage.category")}</p>
                  {categoryCounts.map(([value, count]) =>
                    option("category", categories, value, value, count),
                  )}
                </div>
              ) : null}

              {platformCounts.length ? (
                <div className={styles.filterGroup}>
                  <p className={common.eyebrow}>{trans("searchPage.platform")}</p>
                  {platformCounts.map(([value, count]) =>
                    option(
                      "platform",
                      platforms,
                      value,
                      trans(`creatorView.platformName.${value}` as never),
                      count,
                    ),
                  )}
                </div>
              ) : null}

              {filtered ? (
                <Button variant="outline" size="sm" onClick={clearFilters}>
                  <X data-icon="inline-start" />
                  {trans("searchPage.clearFilters")}
                </Button>
              ) : null}
            </aside>

            <Card className={styles.results}>
              <div className={styles.resultsHead}>
                <span>
                  {trans(sort === "name" ? "searchPage.showingName" : "searchPage.showing", {
                    shown: page.length,
                    total: sorted.length,
                  })}
                </span>
                <span>
                  {data.semantic
                    ? trans("search.semantic", { encoder: data.encoder ?? "" })
                    : trans("search.namesOnly")}
                </span>
              </div>

              {sorted.length === 0 ? (
                <Empty className={styles.empty}>
                  <EmptyHeader>
                    <EmptyTitle>{trans("searchPage.filteredTitle")}</EmptyTitle>
                    <EmptyDescription>
                      {trans("searchPage.filteredText", { count: inTypes.length })}
                    </EmptyDescription>
                  </EmptyHeader>
                  <EmptyContent>
                    <Button variant="outline" size="sm" onClick={clearFilters}>
                      <X data-icon="inline-start" />
                      {trans("searchPage.clearFilters")}
                    </Button>
                  </EmptyContent>
                </Empty>
              ) : (
                <ul className={styles.list}>
                  {page.map((hit) => (
                    <ResultRow key={`${hit.kind}-${hit.id}`} hit={hit} words={words} />
                  ))}
                </ul>
              )}

              {sorted.length > page.length ? (
                <div className={styles.more}>
                  <Button variant="outline" size="sm" onClick={() => setShown((n) => n + PAGE)}>
                    <ChevronDown data-icon="inline-start" />
                    {trans("searchPage.showMore", {
                      count: Math.min(PAGE, sorted.length - page.length),
                    })}
                  </Button>
                </div>
              ) : null}
            </Card>
          </div>
        </>
      )}
    </section>
  );
}

// One result: type icon, title and type badge, subtitle, categories and platforms; then how it
// matched and the button that opens it.
function ResultRow({ hit, words }: { hit: SearchHit; words: string[] }) {
  const role = useAuthStore((state) => state.activeRole);
  const to = hitLink(hit, role);
  const Icon = kindIcon[hit.kind];
  const { categories, platforms } = splitTags(hit);
  const title = <Highlight text={hit.title} words={words} />;
  return (
    <li className={styles.row}>
      <span className={styles.rowIcon}>
        <Icon aria-hidden />
      </span>
      <div className={styles.rowText}>
        <p className={styles.rowTitleLine}>
          {to ? (
            <Link to={to} className={styles.rowTitle}>
              {title}
            </Link>
          ) : (
            <span className={styles.rowTitle}>{title}</span>
          )}
          <Badge variant="secondary">{trans(`searchPage.kind.${hit.kind}`)}</Badge>
        </p>
        {hit.subtitle ? (
          <p className={styles.rowSubtitle}>
            <Highlight text={hit.subtitle} words={words} />
          </p>
        ) : null}
        {categories.length || platforms.length ? (
          <p className={styles.rowMeta}>
            {categories.length ? (
              <span>
                <Highlight text={categories.join(" · ")} words={words} />
              </span>
            ) : null}
            {platforms.map((p) => (
              <PlatformIcon key={p} platform={p as Platform} size="sm" labelled />
            ))}
          </p>
        ) : null}
      </div>
      <div className={styles.rowSide}>
        {hit.reason === "name" ? (
          <Badge className={common.badgeSuccess}>{trans("searchPage.nameMatch")}</Badge>
        ) : (
          <span className={styles.similarity} title={trans("searchPage.similarTitle")}>
            {trans("searchPage.similar", {
              value: `${Math.round((hit.similarity ?? 0) * 100)}%`,
            })}
          </span>
        )}
        {to ? (
          <Link to={to} className={buttonVariants({ variant: "outline", size: "sm" })}>
            {trans(`searchPage.view.${hit.kind}`)}
          </Link>
        ) : (
          <span className={common.hint}>{trans("searchPage.noLink")}</span>
        )}
      </div>
    </li>
  );
}

export { SearchPage as Component };
