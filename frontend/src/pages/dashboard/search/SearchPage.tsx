import { zodResolver } from "@hookform/resolvers/zod";
import { Search } from "lucide-react";
import { useEffect, useMemo } from "react";
import { Controller, useForm } from "react-hook-form";
import { Link, useSearchParams } from "react-router-dom";
import { z } from "zod";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { FormError } from "@/components/FormError";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { useAuthStore } from "@/features/auth/authStore";
import { isMatchingV2Enabled } from "@/features/matching/flags";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { searchService, type SearchKind } from "@/services/Search/searchService";
import common from "@/common.module.scss";

import styles from "./SearchPage.module.scss";

const allKinds = ["brand", "campaign", "creator"] as const;

export function SearchPage() {
  const role = useAuthStore((state) => state.activeRole ?? state.user?.roles[0] ?? null);
  const isCreator = role === "CREATOR";
  const matchingOn = isMatchingV2Enabled();
  const kinds = allKinds.filter((value) => !isCreator || value !== "creator");
  const [params, setParams] = useSearchParams();
  const q = params.get("q")?.trim() ?? "";
  const selected = params.get("kind");
  const kind = kinds.find((item) => item === selected);
  const rawOffset = Number(params.get("offset") ?? 0);
  const offset = Number.isInteger(rawOffset) ? Math.max(0, Math.min(1000, rawOffset)) : 0;
  const schema = useMemo(
    () =>
      z.object({
        q: z.string().trim().min(2, trans("search.queryRequired")).max(500),
      }),
    [],
  );
  const { control, handleSubmit, formState, reset } = useForm<{ q: string }>({
    defaultValues: { q },
    resolver: zodResolver(schema),
  });
  const results = useApi(searchService.search);
  const { execute, reset: clearResults } = results;

  useEffect(() => {
    reset({ q });
    clearResults();
    if (q.length >= 2) void execute(q, kind, offset);
  }, [q, kind, offset, role, execute, reset, clearResults]);

  const change = (nextKind?: SearchKind, nextOffset = 0) => {
    setParams({
      ...(q ? { q } : {}),
      ...(nextKind ? { kind: nextKind } : {}),
      ...(nextOffset ? { offset: String(nextOffset) } : {}),
    });
  };
  const label = (value: SearchKind) => trans(`search.kind.${value}`);

  return (
    <div className={styles.root}>
      <header className={common.pageHeader}>
        <h1 className={common.pageTitle}>{trans("search.title")}</h1>
        <p className={common.pageDescription}>{trans("search.description")}</p>
      </header>
      <form
        className={styles.queryForm}
        onSubmit={handleSubmit((values) => {
          setParams({ q: values.q, ...(kind ? { kind } : {}) });
        })}
      >
        <Field className={styles.queryField}>
          <FieldLabel htmlFor="global-query">{trans("search.queryLabel")}</FieldLabel>
          <Controller
            name="q"
            control={control}
            render={({ field }) => (
              <Input
                id="global-query"
                name={field.name}
                value={field.value}
                onChange={field.onChange}
                onBlur={field.onBlur}
                maxLength={500}
                placeholder={trans("search.placeholder")}
                aria-describedby="global-query-error"
              />
            )}
          />
          <FormError id="global-query-error" message={formState.errors.q?.message} />
        </Field>
        <Button type="submit" disabled={results.isLoading}>
          {results.isLoading ? <Spinner /> : <Search aria-hidden />}
          {trans("search.submit")}
        </Button>
      </form>
      <div className={styles.filters} role="group" aria-label={trans("search.filterLabel")}>
        <Button
          variant={!kind ? "secondary" : "outline"}
          onClick={() => change()}
          aria-pressed={!kind}
        >
          {trans("search.all")}
        </Button>
        {kinds.map((value) => (
          <Button
            key={value}
            variant={kind === value ? "secondary" : "outline"}
            aria-pressed={kind === value}
            onClick={() => change(value)}
          >
            {label(value)}
            {results.data ? ` (${results.data.counts[value]})` : ""}
          </Button>
        ))}
      </div>
      {results.error ? (
        <ErrorScreen error={results.error} onRetry={() => void execute(q, kind, offset)} />
      ) : (
        <section className={styles.results} aria-live="polite" aria-busy={results.isLoading}>
          {results.isLoading && <p className={common.mutedText}>{trans("search.loading")}</p>}
          {!q && <p className={common.mutedText}>{trans("search.start")}</p>}
          {results.data && !results.isLoading && (
            <>
              <p className={common.hint}>{trans("search.count", { count: results.data.total })}</p>
              {results.data.items.length === 0 && <p>{trans("search.empty")}</p>}
              {results.data.items.map((item) => (
                <Card key={`${item.kind}:${item.id}`}>
                  <CardContent className={styles.resultContent}>
                    <Badge variant="outline">{label(item.kind)}</Badge>
                    <h2 className={common.sectionHeading}>{item.title}</h2>
                    <p className={styles.snippet}>{item.snippet}</p>
                    {matchingOn && (
                      <div className={styles.matchLinks}>
                        <p className={common.hint}>{item.reason}</p>
                        <SeeFit kind={item.kind} id={item.id} isCreator={isCreator} />
                      </div>
                    )}
                  </CardContent>
                </Card>
              ))}
              <div className={styles.filters}>
                {offset > 0 && (
                  <Button variant="outline" onClick={() => change(kind, offset - 10)}>
                    {trans("search.previous")}
                  </Button>
                )}
                {offset + 10 < results.data.total && offset < 1000 && (
                  <Button variant="outline" onClick={() => change(kind, offset + 10)}>
                    {trans("search.next")}
                  </Button>
                )}
              </div>
            </>
          )}
        </section>
      )}
    </div>
  );
}

/** A05: results stay relevance only; this only links to where the fit is worked out. */
function SeeFit({ kind, id, isCreator }: { kind: SearchKind; id: string; isCreator: boolean }) {
  if (kind === "brand")
    return (
      <Link className={common.link} to={paths.dashboard.brandPublic(id)}>
        {trans("matching.search.brandPage")}
      </Link>
    );
  if (kind === "campaign" && isCreator)
    return (
      <Link className={common.link} to={paths.dashboard.opportunities}>
        {trans("matching.search.seeFitOpportunities")}
      </Link>
    );
  if (kind === "creator" && !isCreator)
    return (
      <Link className={common.link} to={paths.dashboard.campaigns}>
        {trans("matching.search.seeFitDiscover")}
      </Link>
    );
  return null;
}

export { SearchPage as Component };
