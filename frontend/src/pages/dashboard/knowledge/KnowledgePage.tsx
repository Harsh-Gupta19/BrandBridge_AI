import { CircleCheck, FileText, Upload } from "lucide-react";
import { useEffect } from "react";
import { Link, Navigate } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { AskPanel } from "@/features/knowledge/AskPanel";
import { isRagEnabled } from "@/features/knowledge/flags";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { brandService } from "@/services/Brands/brandService";
import { type BrandDocument, DocumentIngestStatus } from "@/services/Brands/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./KnowledgePage.module.scss";

/** How often the list refreshes while a document is still being read. */
export const POLL_MS = 5000;

const isReading = (document: BrandDocument) =>
  document.ingest_status === DocumentIngestStatus.Pending ||
  document.ingest_status === DocumentIngestStatus.Processing;

function StatusBadge({ document }: { document: BrandDocument }) {
  const label = trans(`knowledge.documents.status.${document.ingest_status}`);
  if (isReading(document)) {
    return (
      <Badge className={common.badgeWarning}>
        <Spinner />
        {label}
      </Badge>
    );
  }
  if (document.ingest_status === DocumentIngestStatus.Failed) {
    return <Badge className={common.badgeDestructive}>{label}</Badge>;
  }
  return (
    <Badge className={common.badgeSuccess}>
      <CircleCheck aria-hidden />
      {label}
    </Badge>
  );
}

function DocumentRow({ document }: { document: BrandDocument }) {
  const failed = document.ingest_status === DocumentIngestStatus.Failed;
  return (
    <li className={styles.document}>
      <FileText className={styles.documentIcon} aria-hidden />
      <div className={mergeClassProp(common.textColumn, common.grow)}>
        <span className={styles.documentName}>{document.filename}</span>
        {failed ? (
          <span className={styles.documentError}>
            {document.error ?? trans("knowledge.documents.failed")}
          </span>
        ) : (
          document.ingest_status === DocumentIngestStatus.Ready && (
            <span className={common.hint}>
              {trans("knowledge.documents.details", {
                pages: document.page_count ?? "—",
                sections: document.sections ?? "—",
              })}
            </span>
          )
        )}
      </div>
      <StatusBadge document={document} />
    </li>
  );
}

// Brand · Knowledge: the brand's documents with their reading status (refreshing every 5 s
// while any is still being read) and "ask your documents". Behind VITE_RAG_ENABLED.
export function KnowledgePage() {
  const documents = useApi((signal) => brandService.listMyDocuments(signal), { immediate: true });
  const reading = (documents.data ?? []).some(isReading);
  const { execute } = documents;

  useEffect(() => {
    if (!reading) return undefined;
    const timer = window.setTimeout(() => void execute(), POLL_MS);
    return () => window.clearTimeout(timer);
  }, [reading, documents.data, execute]);

  if (!isRagEnabled()) return <Navigate to={paths.dashboard.home} replace />;

  return (
    <div className={styles.root}>
      <header className={common.pageHeader}>
        <p className={common.pageEyebrow}>{trans("knowledge.eyebrow")}</p>
        <h1 className={common.pageTitle}>{trans("knowledge.title")}</h1>
        <p className={common.pageDescription}>{trans("knowledge.description")}</p>
      </header>

      <div className={styles.columns}>
        <Card className={styles.documentsCard}>
          <CardHeader>
            <CardTitle>{trans("knowledge.documents.title")}</CardTitle>
          </CardHeader>
          <CardContent className={common.stackSmall}>
            {documents.isLoading && !documents.data ? (
              <PageLoader />
            ) : documents.error && !documents.data ? (
              <ErrorScreen error={documents.error} onRetry={() => void execute()} />
            ) : (documents.data ?? []).length === 0 ? (
              <p className={common.mutedText}>{trans("knowledge.documents.empty")}</p>
            ) : (
              <ul className={styles.documents}>
                {(documents.data ?? []).map((document) => (
                  <DocumentRow key={document.id} document={document} />
                ))}
              </ul>
            )}
            {reading && (
              <p className={common.hint} role="status">
                {trans("knowledge.documents.readingNote")}
              </p>
            )}
            <Link
              to={paths.dashboard.brandSetup.products}
              className={mergeClassProp(buttonVariants({ variant: "outline", size: "sm" }), styles.upload)}
            >
              <Upload aria-hidden />
              {trans("knowledge.documents.upload")}
            </Link>
          </CardContent>
        </Card>

        <AskPanel audience="brand" className={styles.askPanel} />
      </div>
    </div>
  );
}

export { KnowledgePage as Component };
