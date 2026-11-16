import { zodResolver } from "@hookform/resolvers/zod";
import { Sparkles } from "lucide-react";
import { useMemo, useRef } from "react";
import { Controller, useForm } from "react-hook-form";
import { Link } from "react-router-dom";
import { z } from "zod";

import { paths } from "@/app/paths";
import { FormError } from "@/components/FormError";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Progress } from "@/components/ui/progress";
import { Spinner } from "@/components/ui/spinner";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { mlProbeService } from "@/services/MlProbes/mlProbeService";
import type { CategoryProbeRequest, CategoryScore } from "@/services/MlProbes/types";
import common from "@/common.module.scss";
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./CategoryProbePage.module.scss";

const createProbeSchema = () =>
  z.object({
    text: z
      .string()
      .trim()
      .min(3, trans("pages.categoryProbe.textTooShort"))
      .max(5000, trans("pages.categoryProbe.textTooLong")),
    neighbours: z.coerce.number().int().min(1).max(50),
  });

type ProbeForm = z.infer<ReturnType<typeof createProbeSchema>>;

/** Bars for centroid cosines: they sit in a narrow band, so scale them between min and max. */
function relativeWidths(scores: CategoryScore[]): number[] {
  const values = scores.map((s) => s.score);
  const min = Math.min(...values);
  const max = Math.max(...values);
  if (max === min) return values.map(() => 100);
  return values.map((v) => 20 + (80 * (v - min)) / (max - min));
}

// Dev tool: which categories a bio or a post belongs to, from the creator embeddings.
export function CategoryProbePage() {
  const schema = useMemo(createProbeSchema, []);
  const formRef = useRef<HTMLFormElement>(null);
  const form = useForm<ProbeForm>({
    resolver: zodResolver(schema),
    defaultValues: { text: "", neighbours: 15 },
  });
  const probe = useApi((signal, body: CategoryProbeRequest) =>
    mlProbeService.categoryProbe(signal, body),
  );

  const submit = form.handleSubmit(
    (values) => void probe.execute(values),
    () => focusFirstInvalid(formRef.current),
  );
  const result = probe.data;
  const centroidWidths = result ? relativeWidths(result.by_centroid) : [];

  return (
    <section className={styles.root}>
      <header className={common.pageHeader}>
        <p className={common.pageEyebrow}>{trans("pages.categoryProbe.eyebrow")}</p>
        <h1 className={common.pageTitle}>{trans("pages.categoryProbe.title")}</h1>
        <p className={common.pageDescription}>{trans("pages.categoryProbe.description")}</p>
      </header>

      <Card>
        <CardContent>
          <form ref={formRef} className={styles.form} onSubmit={submit} noValidate>
            <Controller
              name="text"
              control={form.control}
              render={({ field, fieldState }) => (
                <Field>
                  <FieldLabel htmlFor="probe-text">
                    {trans("pages.categoryProbe.textLabel")}
                  </FieldLabel>
                  <Textarea
                    id="probe-text"
                    name={field.name}
                    value={field.value}
                    onChange={field.onChange}
                    onBlur={field.onBlur}
                    className={styles.textarea}
                    placeholder={trans("pages.categoryProbe.textPlaceholder")}
                    aria-invalid={fieldState.invalid || undefined}
                    aria-describedby={fieldState.error ? "probe-text-error" : undefined}
                  />
                  <FormError id="probe-text-error" message={fieldState.error?.message} />
                </Field>
              )}
            />
            <div className={styles.controls}>
              <Controller
                name="neighbours"
                control={form.control}
                render={({ field }) => (
                  <Field className={styles.neighboursField}>
                    <FieldLabel htmlFor="probe-neighbours">
                      {trans("pages.categoryProbe.neighboursLabel")}
                    </FieldLabel>
                    <Input
                      id="probe-neighbours"
                      type="number"
                      min={1}
                      max={50}
                      name={field.name}
                      value={field.value}
                      onChange={field.onChange}
                      onBlur={field.onBlur}
                    />
                  </Field>
                )}
              />
              <Button type="submit" size="lg" disabled={probe.isLoading}>
                {probe.isLoading ? <Spinner /> : <Sparkles aria-hidden />}
                {probe.isLoading
                  ? trans("pages.categoryProbe.analysing")
                  : trans("pages.categoryProbe.analyse")}
              </Button>
            </div>
            {probe.error && (
              <Alert variant="destructive">
                <AlertDescription>{probe.error.message}</AlertDescription>
              </Alert>
            )}
          </form>
        </CardContent>
      </Card>

      {!result && !probe.isLoading && (
        <Empty>
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <Sparkles aria-hidden />
            </EmptyMedia>
            <EmptyTitle>{trans("pages.categoryProbe.emptyTitle")}</EmptyTitle>
            <EmptyDescription>{trans("pages.categoryProbe.emptyDescription")}</EmptyDescription>
          </EmptyHeader>
        </Empty>
      )}

      {result && (
        <>
          <Card className={common.cardCompact}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>
                {trans("pages.categoryProbe.embeddedTitle")}
              </CardTitle>
              <CardDescription>{trans("pages.categoryProbe.embeddedHint")}</CardDescription>
            </CardHeader>
            <CardContent>
              <p className={styles.embeddedText}>{result.embedded_text}</p>
            </CardContent>
          </Card>

          <div className={styles.scoreColumns}>
            <Card>
              <CardHeader>
                <CardTitle className={common.cardTitle}>
                  {trans("pages.categoryProbe.voteTitle")}
                </CardTitle>
                <CardDescription>
                  {trans("pages.categoryProbe.voteHint", { count: result.neighbours.length })}
                </CardDescription>
              </CardHeader>
              <CardContent className={styles.scoreList}>
                {result.by_vote.map((score) => (
                  <div key={score.category} className={styles.scoreRow}>
                    <span className={styles.scoreName}>{score.category}</span>
                    <Progress value={Math.round(score.score * 100)} />
                    <span className={styles.scoreValue}>{Math.round(score.score * 100)}%</span>
                  </div>
                ))}
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle className={common.cardTitle}>
                  {trans("pages.categoryProbe.centroidTitle")}
                </CardTitle>
                <CardDescription>{trans("pages.categoryProbe.centroidHint")}</CardDescription>
              </CardHeader>
              <CardContent className={styles.scoreList}>
                {result.by_centroid.map((score, i) => (
                  <div key={score.category} className={styles.scoreRow}>
                    <span className={styles.scoreName}>{score.category}</span>
                    <Progress value={centroidWidths[i]} />
                    <span className={styles.scoreValue}>{score.score.toFixed(3)}</span>
                  </div>
                ))}
              </CardContent>
            </Card>
          </div>

          <Card className={mergeClassProp(common.cardCompact)}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>
                {trans("pages.categoryProbe.neighboursTitle")}
              </CardTitle>
              <CardDescription className={styles.indexNote}>
                {trans("pages.categoryProbe.indexSize", { count: result.index_size })}
              </CardDescription>
            </CardHeader>
            <CardContent>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>{trans("pages.categoryProbe.neighbourName")}</TableHead>
                    <TableHead>{trans("pages.categoryProbe.neighbourCategories")}</TableHead>
                    <TableHead className={styles.similarity}>
                      {trans("pages.categoryProbe.neighbourSimilarity")}
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {result.neighbours.map((creator) => (
                    <TableRow key={creator.creator_id}>
                      <TableCell>
                        <Link
                          className={common.link}
                          to={paths.dashboard.creatorDetail(creator.creator_id)}
                        >
                          {creator.display_name}
                        </Link>
                      </TableCell>
                      <TableCell>
                        <div className={styles.categories}>
                          {creator.categories.map((category) => (
                            <Badge key={category} variant="secondary">
                              {category}
                            </Badge>
                          ))}
                        </div>
                      </TableCell>
                      <TableCell className={styles.similarity}>
                        {creator.similarity.toFixed(3)}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </CardContent>
          </Card>
        </>
      )}
    </section>
  );
}

export { CategoryProbePage as Component };
