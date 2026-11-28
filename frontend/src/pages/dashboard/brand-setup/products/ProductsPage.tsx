import { zodResolver } from "@hookform/resolvers/zod";
import {
  Archive,
  ArchiveRestore,
  BookOpen,
  CircleAlert,
  CircleCheck,
  FileText,
  PencilLine,
  Plus,
  Rocket,
  Sparkles,
  Upload,
} from "lucide-react";
import { type DragEvent, useEffect, useMemo, useRef, useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { z as zod } from "zod";

import { FormError } from "@/components/FormError";
import { RequiredMark } from "@/components/RequiredMark";
import { RailCard, RailFact } from "@/pages/dashboard/creator-setup/RailCard";
import { SetupFooter } from "@/pages/dashboard/creator-setup/SetupFooter";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
  InputGroupText,
} from "@/components/ui/input-group";
import { Progress } from "@/components/ui/progress";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectSeparator,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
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
  PRODUCT_CATEGORIES,
  productCategoryLabel,
} from "@/features/brands/setup/catalog";
import { suggestProductCategories } from "@/features/brands/setup/categorySuggestions";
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
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { BrandSetupColumns } from "../BrandSetupColumns";
import { OtherValueDialog } from "../OtherValueDialog";
import { ProductDescriptionDialog } from "./ProductDescriptionDialog";
import { createDescriptionSchema, PRODUCT_DESCRIPTION_MAX } from "./productDescription";

import styles from "./ProductsPage.module.scss";

// "Other" in the category list: the brand types its own category.
const OTHER_CATEGORY = "other";

function createProductSchema(existing: BrandProduct[]) {
  return zod
    .object({
    name: zod
      .string()
      .trim()
      .min(1, trans("brandSetup.products.validation.nameRequired"))
      .max(255)
      .refine(
        (value) => !existing.some((p) => p.name.toLowerCase() === value.toLowerCase()),
        { message: trans("brandSetup.products.validation.duplicate") },
      ),
    category: zod.string(),
    category_other: zod.string().trim().max(80),
    description: createDescriptionSchema(),
    price: zod
      .string()
      .trim()
      .refine((value) => !value || /^\d{1,10}(\.\d{1,2})?$/.test(value.replace(/,/g, "")), {
        message: trans("brandSetup.products.validation.priceInvalid"),
      }),
    })
    .refine((values) => values.category !== OTHER_CATEGORY || values.category_other.length > 0, {
      path: ["category_other"],
      message: trans("brandSetup.products.validation.categoryOtherRequired"),
    });
}

type ProductValues = zod.infer<ReturnType<typeof createProductSchema>>;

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
  const formRef = useRef<HTMLFormElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const [adding, setAdding] = useState(false);
  const [needOne, setNeedOne] = useState(false);
  const [uploadError, setUploadError] = useState<string>();
  const [dragging, setDragging] = useState(false);
  // The product whose description is being added or edited in the dialog.
  const [describing, setDescribing] = useState<BrandProduct | null>(null);

  const products = useMemo(() => profile?.products ?? [], [profile]);
  const schema = useMemo(() => createProductSchema(products), [products]);
  const form = useForm<ProductValues>({
    resolver: zodResolver(schema),
    defaultValues: { name: "", category: "", category_other: "", description: "", price: "" },
  });

  // Suggested categories follow the product name being typed until the brand picks one.
  const [categoryPicked, setCategoryPicked] = useState(false);
  // "Other: type your own" opens a dialog to name the category.
  const [categoryDialog, setCategoryDialog] = useState(false);
  const categoryOther = form.watch("category_other");
  const typedName = form.watch("name");
  const suggestions = useMemo(
    () => (profile ? suggestProductCategories(profile, typedName) : []),
    [profile, typedName],
  );
  const topSuggestion = suggestions[0]?.category ?? "";
  useEffect(() => {
    if (adding && !categoryPicked) form.setValue("category", topSuggestion);
  }, [adding, categoryPicked, topSuggestion, form]);
  const suggestedValues = new Set(suggestions.map((entry) => entry.category));
  const closeRow = () => {
    form.reset();
    setCategoryPicked(false);
    setAdding(false);
  };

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

  const addProduct = form.handleSubmit(
    async (values) => {
      const saved = await change.execute([
        {
          name: values.name.trim(),
          category:
            values.category === OTHER_CATEGORY ? values.category_other.trim() : values.category || null,
          description: values.description.trim() || null,
          price_inr: values.price ? Number(values.price.replace(/,/g, "")) : null,
          status: BrandProductStatus.Active,
        },
      ]);
      if (saved) {
        closeRow();
        setNeedOne(false);
      }
    },
    () => focusFirstInvalid(formRef.current),
  );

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
          {!adding ? (
            <Button type="button" variant="outline" onClick={() => setAdding(true)}>
              <Plus data-icon="inline-start" />
              {trans("brandSetup.products.add")}
            </Button>
          ) : null}
        </CardHeader>
        <CardContent className={common.stack}>
          <form ref={formRef} id="product-form" onSubmit={(event) => void addProduct(event)} noValidate>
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
                        <div className={styles.rowActions}>
                        {!retired ? (
                          <Button
                            type="button"
                            variant="ghost"
                            size="sm"
                            disabled={describe.isLoading}
                            onClick={() => {
                              describe.reset();
                              setDescribing(product);
                            }}
                          >
                            <PencilLine data-icon="inline-start" />
                            {product.description
                              ? trans("brandSetup.products.editDescription")
                              : trans("brandSetup.products.describe")}
                          </Button>
                        ) : null}
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          disabled={change.isLoading}
                          onClick={() =>
                            void change.execute([
                              toWrite(
                                product,
                                retired ? BrandProductStatus.Active : BrandProductStatus.Retired,
                              ),
                            ])
                          }
                        >
                          {retired ? <ArchiveRestore data-icon="inline-start" /> : <Archive data-icon="inline-start" />}
                          {retired ? trans("brandSetup.products.reactivate") : trans("brandSetup.products.retire")}
                        </Button>
                        </div>
                      </TableCell>
                    </TableRow>
                  );
                })}
                {adding ? (
                  <TableRow className={styles.newRow}>
                    <TableCell>
                      <Controller
                        control={form.control}
                        name="name"
                        render={({ field, fieldState }) => (
                          <>
                            <Input
                              name={field.name}
                              value={field.value}
                              onChange={field.onChange}
                              onBlur={field.onBlur}
                              autoFocus
                              className={styles.nameInput}
                              placeholder={trans("brandSetup.products.namePlaceholder")}
                              aria-label={trans("brandSetup.products.name")}
                              aria-invalid={fieldState.invalid || undefined}
                              aria-describedby="product-name-error"
                            />
                            <FormError id="product-name-error" message={fieldState.error?.message} />
                          </>
                        )}
                      />
                    </TableCell>
                    <TableCell>
                      <Controller
                        control={form.control}
                        name="category"
                        render={({ field }) => (
                          <div className={mergeClassProp(common.stackTight, styles.categoryCell)}>
                            <Select
                              value={field.value}
                              onValueChange={(value) => {
                                if (value === OTHER_CATEGORY) {
                                  setCategoryDialog(true);
                                  return;
                                }
                                setCategoryPicked(true);
                                field.onChange(value);
                              }}
                            >
                              <SelectTrigger className={common.fullWidth} aria-label={trans("brandSetup.products.category")}>
                                <SelectValue placeholder={trans("brandSetup.products.selectCategory")} />
                              </SelectTrigger>
                              <SelectContent>
                                <SelectGroup>
                                  <SelectLabel className={styles.suggestedLabel}>
                                    <Sparkles aria-hidden />
                                    {trans("brandSetup.products.suggestedGroup")}
                                  </SelectLabel>
                                  {suggestions.length ? (
                                    suggestions.map((entry) => (
                                      <SelectItem key={entry.category} value={entry.category}>
                                        {productCategoryLabel(entry.category)}
                                      </SelectItem>
                                    ))
                                  ) : (
                                    <p className={styles.noSuggestions}>{trans("brandSetup.products.noSuggestions")}</p>
                                  )}
                                </SelectGroup>
                                <SelectSeparator />
                                <SelectGroup>
                                  <SelectLabel>{trans("brandSetup.products.allCategories")}</SelectLabel>
                                  {PRODUCT_CATEGORIES.filter(
                                    (category) =>
                                      category.value !== OTHER_CATEGORY && !suggestedValues.has(category.value),
                                  ).map((category) => (
                                    <SelectItem key={category.value} value={category.value}>
                                      {trans(category.labelKey)}
                                    </SelectItem>
                                  ))}
                                  <SelectItem value={OTHER_CATEGORY}>
                                    {/* Shows what the brand named it, once they have. */}
                                    {field.value === OTHER_CATEGORY && categoryOther
                                      ? categoryOther
                                      : trans("brandSetup.products.otherCategory")}
                                  </SelectItem>
                                </SelectGroup>
                              </SelectContent>
                            </Select>
                            {field.value === OTHER_CATEGORY ? (
                              <p className={mergeClassProp(common.hint, styles.suggestedHint)}>
                                {trans("brandSetup.products.otherCategoryNote")}
                                <Button
                                  type="button"
                                  variant="link"
                                  size="sm"
                                  className={styles.otherChange}
                                  onClick={() => setCategoryDialog(true)}
                                >
                                  {trans("brandSetup.otherDialog.change")}
                                </Button>
                              </p>
                            ) : !suggestions.length ? (
                              <p className={mergeClassProp(common.hint, styles.suggestedHint)}>
                                <Sparkles aria-hidden />
                                {trans("brandSetup.products.noSuggestions")}
                              </p>
                            ) : !categoryPicked && suggestions[0] && field.value === topSuggestion ? (
                              <p className={mergeClassProp(common.hint, styles.suggestedHint)}>
                                <Sparkles aria-hidden />
                                {trans(`brandSetup.products.suggestedFrom.${suggestions[0].source}`)}
                              </p>
                            ) : null}
                            <FormError
                              id="product-category-error"
                              message={form.formState.errors.category_other?.message}
                            />
                            <OtherValueDialog
                              open={categoryDialog}
                              id="category-other"
                              title={trans("brandSetup.products.otherCategoryTitle")}
                              description={trans("brandSetup.products.otherCategoryDescription")}
                              label={trans("brandSetup.products.category")}
                              placeholder={trans("brandSetup.products.otherCategoryPlaceholder")}
                              requiredMessage={trans("brandSetup.products.validation.categoryOtherRequired")}
                              maxLength={80}
                              initialValue={categoryOther}
                              onCancel={() => setCategoryDialog(false)}
                              onSave={(text) => {
                                form.setValue("category_other", text, { shouldValidate: true });
                                setCategoryPicked(true);
                                field.onChange(OTHER_CATEGORY);
                                setCategoryDialog(false);
                              }}
                            />
                          </div>
                        )}
                      />
                    </TableCell>
                    <TableCell>
                      <Controller
                        control={form.control}
                        name="price"
                        render={({ field, fieldState }) => (
                          <>
                            <InputGroup className={styles.priceInput}>
                              <InputGroupAddon>
                                <InputGroupText>₹</InputGroupText>
                              </InputGroupAddon>
                              <InputGroupInput
                                name={field.name}
                                value={field.value}
                                onChange={field.onChange}
                                onBlur={field.onBlur}
                                inputMode="decimal"
                                placeholder={trans("brandSetup.products.pricePlaceholder")}
                                aria-label={trans("brandSetup.products.price")}
                                aria-invalid={fieldState.invalid || undefined}
                                aria-describedby="product-price-error"
                              />
                            </InputGroup>
                            <FormError id="product-price-error" message={fieldState.error?.message} />
                          </>
                        )}
                      />
                    </TableCell>
                    <TableCell>
                      <Badge variant="outline">{trans("brandSetup.products.unsaved")}</Badge>
                    </TableCell>
                    <TableCell className={styles.actionsCell}>
                      <div className={styles.rowActions}>
                        <Button type="submit" size="sm" disabled={change.isLoading}>
                          {change.isLoading ? <Spinner /> : null}
                          {trans("brandSetup.products.addRow")}
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          onClick={closeRow}
                        >
                          {trans("brandSetup.products.cancelRow")}
                        </Button>
                      </div>
                    </TableCell>
                  </TableRow>
                ) : null}
                {adding ? (
                  <TableRow className={mergeClassProp(styles.newRow, styles.newDescriptionRow)}>
                    <TableCell colSpan={5}>
                      <Controller
                        control={form.control}
                        name="description"
                        render={({ field, fieldState }) => (
                          <div className={common.stackTight}>
                            <label htmlFor="new-product-description" className={styles.descriptionLabel}>
                              {trans("brandSetup.products.descriptionLabel")}
                            </label>
                            <Textarea
                              id="new-product-description"
                              name={field.name}
                              value={field.value}
                              onChange={field.onChange}
                              onBlur={field.onBlur}
                              rows={2}
                              className={styles.descriptionInput}
                              placeholder={trans("brandSetup.products.descriptionPlaceholder")}
                              aria-invalid={fieldState.invalid || undefined}
                              aria-describedby="new-product-description-hint new-product-description-error"
                            />
                            <p id="new-product-description-hint" className={mergeClassProp(common.hint, styles.descriptionHint)}>
                              <span>{trans("brandSetup.products.descriptionHint")}</span>
                              <span className={common.numeric}>
                                {trans("brandSetup.products.descriptionCount", {
                                  count: field.value.length,
                                  max: PRODUCT_DESCRIPTION_MAX,
                                })}
                              </span>
                            </p>
                            <FormError id="new-product-description-error" message={fieldState.error?.message} />
                          </div>
                        )}
                      />
                    </TableCell>
                  </TableRow>
                ) : null}
              </TableBody>
            </Table>
          </form>
          <ProductDescriptionDialog
            product={describing}
            saving={describe.isLoading}
            error={describe.error?.message}
            onCancel={() => setDescribing(null)}
            onSave={(description) => {
              if (describing) void describe.execute({ ...toWrite(describing), description: description || null });
            }}
          />
          {!products.length && !adding ? (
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
