import {
  Archive,
  ArchiveRestore,
  BookOpen,
  CircleAlert,
  CircleCheck,
  FileText,
  MoreHorizontal,
  PencilLine,
  Plus,
  Rocket,
  Upload,
} from "lucide-react";
import { type DragEvent, useEffect, useMemo, useRef, useState } from "react";

import { FormError } from "@/components/FormError";
import { RequiredMark } from "@/components/RequiredMark";
import { RailCard, RailFact } from "@/pages/dashboard/creator-setup/RailCard";
import { SetupFooter } from "@/pages/dashboard/creator-setup/SetupFooter";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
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
import {
  BRAND_PUBLISH_THRESHOLD,
  brandCompletenessScore,
  canPublishBrand,
} from "@/features/brands/setup/brandSetupFlow";
import {
  MAX_DOCUMENT_BYTES,
  productCategoryLabel,
} from "@/features/brands/setup/catalog";
import { saveBrand, useBrandSetup, useSaveBrandStep } from "@/features/brands/setup/useBrandSetup";
import { formatDate } from "@/features/creators/setup/format";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { brandService } from "@/services/Brands/brandService";
import {
  type BrandDocument,
  type BrandProduct,
  BrandProductStatus,
  type BrandProductWrite,
  BrandProfileStatus,
  BrandSetupStep,
  DocumentIngestStatus,
} from "@/services/Brands/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { BrandSetupColumns } from "../BrandSetupColumns";
import { AddProductDialog } from "./AddProductDialog";
import { ProductDescriptionDialog } from "./ProductDescriptionDialog";

import styles from "./ProductsPage.module.scss";

const toWrite = (product: BrandProduct, status = product.status): BrandProductWrite => ({
  id: product.id,
  name: product.name,
  category: product.category,
  price_inr: product.price_inr,
  status,
});

function DocumentRow({ document }: { document: BrandDocument }) {
  const reading =
    document.ingest_status === DocumentIngestStatus.Pending ||
    document.ingest_status === DocumentIngestStatus.Processing;
  return (
    <li className={styles.document}>
      <FileText className={styles.documentIcon} aria-hidden />
      <div className={mergeClassProp(common.textColumn, common.grow)}>
        <span className={styles.documentName}>{document.filename}</span>
        {reading ? (
          <Progress value={60} className={styles.documentBar} aria-label={trans("brandSetup.products.reading")} />
        ) : document.ingest_status === DocumentIngestStatus.Failed ? (
          <span className={styles.documentError}>{document.error ?? trans("brandSetup.products.failed")}</span>
        ) : (
          <span className={common.hint}>
            {trans("brandSetup.products.ready", {
              pages: document.page_count ?? "—",
              sections: document.sections ?? "—",
            })}
          </span>
        )}
      </div>
      {reading ? (
        <Badge className={common.badgeWarning}>
          <Spinner />
          {trans("brandSetup.products.reading")}
        </Badge>
      ) : document.ingest_status === DocumentIngestStatus.Failed ? (
        <Badge variant="destructive">{trans("brandSetup.products.failed")}</Badge>
      ) : (
        <Badge className={common.badgeSuccess}>
          <CircleCheck aria-hidden />
          {trans("brandSetup.products.readyBadge")}
        </Badge>
      )}
    </li>
  );
}

// D04 · Products & guidelines. Products save as they are added or retired; the guidelines PDF
// is read on the server. "Save and continue" goes to "Profile complete".
export function ProductsPage() {
  const { profile, setProfile, reload, goToStep } = useBrandSetup();
  const save = useSaveBrandStep();
  const fileRef = useRef<HTMLInputElement>(null);
  // The "Add a product" dialog.
  const [adding, setAdding] = useState(false);
  const [needOne, setNeedOne] = useState(false);
  const [uploadError, setUploadError] = useState<string>();
  const [dragging, setDragging] = useState(false);
  // The product whose description is being added or edited in the dialog.
  const [describing, setDescribing] = useState<BrandProduct | null>(null);

  const products = useMemo(() => profile?.products ?? [], [profile]);

  // Add, retire and bring back are saved straight away as a draft of this step.
  const change = useApi(
    (signal, writes: BrandProductWrite[]) =>
      saveBrand(signal, profile, {
        setup_step: BrandSetupStep.Products,
        draft: true,
        products: writes,
      }),
    { onSuccess: setProfile },
  );
  const add = useApi(
    (signal, write: BrandProductWrite) =>
      saveBrand(signal, profile, {
        setup_step: BrandSetupStep.Products,
        draft: true,
        products: [write],
      }),
    {
      onSuccess: (saved) => {
        setProfile(saved);
        setAdding(false);
        setNeedOne(false);
      },
    },
  );
  const describe = useApi(
    (signal, write: BrandProductWrite) =>
      saveBrand(signal, profile, {
        setup_step: BrandSetupStep.Products,
        draft: true,
        products: [write],
      }),
    {
      onSuccess: (saved) => {
        setProfile(saved);
        setDescribing(null);
      },
    },
  );
  const publish = useApi(
    (signal) =>
      saveBrand(signal, profile, { setup_step: BrandSetupStep.Products, draft: true, publish: true }),
    { onSuccess: setProfile },
  );
  const upload = useApi(
    (signal, file: File) => brandService.uploadDocument(signal, profile!.id, file),
    {
      onSuccess: () => void reload(),
      onError: (error) => setUploadError(error.message),
    },
  );

  // Poll while a document is being read.
  const reading = profile?.documents.some(
    (d) =>
      d.ingest_status === DocumentIngestStatus.Processing ||
      d.ingest_status === DocumentIngestStatus.Pending,
  );
  useEffect(() => {
    if (!reading) return;
    const timer = window.setInterval(() => void reload(), 1500);
    return () => window.clearInterval(timer);
  }, [reading, reload]);

  if (!profile) return null;

  const active = products.filter((p) => p.status === BrandProductStatus.Active);
  const percent = Math.round(brandCompletenessScore(profile) * 100);
  const threshold = Math.round((profile.completeness.publish_threshold ?? BRAND_PUBLISH_THRESHOLD) * 100);
  const published = profile.status === BrandProfileStatus.Published;

  const pickFile = (file: File | undefined) => {
    setUploadError(undefined);
    if (!file) return;
    if (file.type !== "application/pdf" && !file.name.toLowerCase().endsWith(".pdf")) {
      setUploadError(trans("brandSetup.products.notPdf"));
      return;
    }
    if (file.size > MAX_DOCUMENT_BYTES) {
      setUploadError(trans("brandSetup.products.tooLarge"));
      return;
    }
    void upload.execute(file);
  };

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    pickFile(event.dataTransfer.files[0]);
  };

  const onContinue = () => {
    if (!active.length) {
      setNeedOne(true);
      return;
    }
    void save.execute({ setup_step: BrandSetupStep.Products });
  };

  return (
    <BrandSetupColumns
      aside={
        <>
          <Card size="sm" className={mergeClassProp(!published && canPublishBrand(profile) && styles.publishReady)}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <Rocket className={common.iconMuted} aria-hidden />
                {trans("brandSetup.products.publishTitle")}
              </CardTitle>
              <CardDescription>
                {published
                  ? trans("brandSetup.products.published")
                  : canPublishBrand(profile)
                    ? trans("brandSetup.products.publishCan", { percent })
                    : trans("brandSetup.products.publishCannot", { percent, threshold })}
              </CardDescription>
            </CardHeader>
            {!published ? (
              <CardContent className={common.stack}>
                <Button
                  type="button"
                  className={common.fullWidth}
                  disabled={!canPublishBrand(profile) || publish.isLoading}
                  onClick={() => void publish.execute()}
                >
                  {publish.isLoading ? <Spinner /> : <Rocket data-icon="inline-start" />}
                  {publish.isLoading
                    ? trans("brandSetup.products.publishing")
                    : trans("brandSetup.products.publish")}
                </Button>
                {publish.error ? <FormError id="publish-error" message={publish.error.message} /> : null}
              </CardContent>
            ) : null}
          </Card>
          <RailCard icon={BookOpen} title={trans("brandSetup.products.rail.title")}>
            <RailFact label={trans("brandSetup.products.rail.productsLabel")}>
              {trans("brandSetup.products.rail.products")}
            </RailFact>
            <RailFact label={trans("brandSetup.products.rail.guidelinesLabel")}>
              {trans("brandSetup.products.rail.guidelines")}
            </RailFact>
            <RailFact label={trans("brandSetup.products.rail.priceLabel")}>
              {trans("brandSetup.products.rail.price")}
            </RailFact>
          </RailCard>
        </>
      }
    >
      <Card className={common.cardRoomy}>
        <CardHeader className={styles.productsHeader}>
          <div className={common.stackTight}>
            <CardTitle className={common.cardTitle}>{trans("brandSetup.products.title")}</CardTitle>
            <CardDescription>{trans("brandSetup.products.description")}</CardDescription>
          </div>
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              add.reset();
              setAdding(true);
            }}
          >
            <Plus data-icon="inline-start" />
            {trans("brandSetup.products.add")}
          </Button>
        </CardHeader>
        <CardContent className={common.stack}>
          <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>
                    {trans("brandSetup.products.name")}
                    <RequiredMark />
                  </TableHead>
                  <TableHead>{trans("brandSetup.products.category")}</TableHead>
                  <TableHead className={styles.priceHead}>{trans("brandSetup.products.price")}</TableHead>
                  <TableHead>{trans("brandSetup.products.status")}</TableHead>
                  <TableHead className={common.srOnly}>{trans("brandSetup.products.actions")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {products.map((product) => {
                  const retired = product.status === BrandProductStatus.Retired;
                  return (
                    <TableRow key={product.id} className={mergeClassProp(retired && styles.retiredRow)}>
                      <TableCell>
                        <div className={common.textColumn}>
                          <span className={styles.productName}>{product.name}</span>
                          {product.description ? (
                            <span className={mergeClassProp(common.hint, styles.productDescription)}>
                              {product.description}
                            </span>
                          ) : null}
                        </div>
                      </TableCell>
                      <TableCell>{productCategoryLabel(product.category)}</TableCell>
                      <TableCell className={mergeClassProp(styles.price, common.numeric)}>
                        {product.price_inr != null ? formatCurrency(product.price_inr) : "—"}
                      </TableCell>
                      <TableCell>
                        {retired ? (
                          <Badge variant="secondary">
                            {product.retired_at
                              ? trans("brandSetup.products.retiredOn", { date: formatDate(product.retired_at) })
                              : trans("brandSetup.products.retired")}
                          </Badge>
                        ) : (
                          <Badge className={common.badgeSuccess}>{trans("brandSetup.products.active")}</Badge>
                        )}
                      </TableCell>
                      <TableCell className={styles.actionsCell}>
                        <DropdownMenu>
                          <DropdownMenuTrigger
                            className={buttonVariants({ variant: "ghost", size: "icon-sm" })}
                            disabled={change.isLoading || describe.isLoading}
                            aria-label={trans("brandSetup.products.rowMenu", { product: product.name })}
                          >
                            <MoreHorizontal aria-hidden />
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end">
                            {!retired ? (
                              <DropdownMenuItem
                                onSelect={() => {
                                  describe.reset();
                                  setDescribing(product);
                                }}
                              >
                                <PencilLine aria-hidden />
                                {product.description
                                  ? trans("brandSetup.products.editDescription")
                                  : trans("brandSetup.products.describe")}
                              </DropdownMenuItem>
                            ) : null}
                            <DropdownMenuItem
                              onSelect={() =>
                                void change.execute([
                                  toWrite(
                                    product,
                                    retired ? BrandProductStatus.Active : BrandProductStatus.Retired,
                                  ),
                                ])
                              }
                            >
                              {retired ? <ArchiveRestore aria-hidden /> : <Archive aria-hidden />}
                              {retired ? trans("brandSetup.products.reactivate") : trans("brandSetup.products.retire")}
                            </DropdownMenuItem>
                          </DropdownMenuContent>
                        </DropdownMenu>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          <AddProductDialog
            open={adding}
            profile={profile}
            products={products}
            saving={add.isLoading}
            error={add.error?.message}
            onCancel={() => setAdding(false)}
            onSave={(write) => void add.execute(write)}
          />
          <ProductDescriptionDialog
            product={describing}
            saving={describe.isLoading}
            error={describe.error?.message}
            onCancel={() => setDescribing(null)}
            onSave={(description) => {
              if (describing) void describe.execute({ ...toWrite(describing), description: description || null });
            }}
          />
          {!products.length ? (
            <p className={mergeClassProp(common.mutedText, styles.empty)}>{trans("brandSetup.products.empty")}</p>
          ) : null}
          {change.error ? (
            <Alert variant="destructive">
              <CircleAlert aria-hidden />
              <AlertDescription>{change.error.message}</AlertDescription>
            </Alert>
          ) : null}
        </CardContent>
      </Card>

      <Card className={common.cardRoomy}>
        <CardHeader>
          <CardTitle className={common.cardTitle}>{trans("brandSetup.products.guidelinesTitle")}</CardTitle>
          <CardDescription>{trans("brandSetup.products.guidelinesDescription")}</CardDescription>
        </CardHeader>
        <CardContent className={common.stack}>
          <div
            className={mergeClassProp(styles.dropzone, dragging && styles.dropzoneActive)}
            onDragOver={(event) => {
              event.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
          >
            {upload.isLoading ? (
              <>
                <Spinner className={styles.dropIcon} />
                <p className={styles.dropText}>{trans("brandSetup.products.uploading", { name: "PDF" })}</p>
              </>
            ) : (
              <>
                <Upload className={styles.dropIcon} aria-hidden />
                <p className={styles.dropText}>
                  {trans("brandSetup.products.drop")}{" "}
                  <Button
                    type="button"
                    variant="link"
                    className={styles.dropLink}
                    onClick={() => fileRef.current?.click()}
                  >
                    {trans("brandSetup.products.choose")}
                  </Button>
                </p>
                <p className={common.hint}>{trans("brandSetup.products.dropHint")}</p>
              </>
            )}
            <input
              ref={fileRef}
              type="file"
              accept="application/pdf,.pdf"
              className={common.srOnly}
              aria-label={trans("brandSetup.products.guidelinesTitle")}
              onChange={(event) => {
                pickFile(event.target.files?.[0]);
                event.target.value = "";
              }}
            />
          </div>
          <FormError id="upload-error" message={uploadError} />
          {profile.documents.length ? (
            <ul className={styles.documents}>
              {profile.documents.map((document) => (
                <DocumentRow key={document.id} document={document} />
              ))}
            </ul>
          ) : null}
        </CardContent>
      </Card>

      {needOne ? (
        <Alert variant="destructive">
          <CircleAlert aria-hidden />
          <AlertTitle>{trans("brandSetup.products.needOne")}</AlertTitle>
        </Alert>
      ) : null}

      <SetupFooter
        onBack={() => goToStep(BrandSetupStep.Company)}
        onContinue={onContinue}
        continueLabel={trans("brandSetup.products.continue")}
        saving={save.isLoading}
        error={save.error}
      />
    </BrandSetupColumns>
  );
}

export { ProductsPage as Component };
