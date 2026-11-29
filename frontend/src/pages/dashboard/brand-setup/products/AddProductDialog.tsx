import { zodResolver } from "@hookform/resolvers/zod";
import { CircleAlert, Sparkles } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { z as zod } from "zod";

import { FormError } from "@/components/FormError";
import { RequiredMark } from "@/components/RequiredMark";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import {
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
  InputGroupText,
} from "@/components/ui/input-group";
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
import { PRODUCT_CATEGORIES, productCategoryLabel } from "@/features/brands/setup/catalog";
import { suggestProductCategories } from "@/features/brands/setup/categorySuggestions";
import { trans } from "@/i18n";
import {
  type BrandProduct,
  BrandProductStatus,
  type BrandProductWrite,
  type BrandProfile,
} from "@/services/Brands/types";
import common from "@/common.module.scss";
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { OtherValueDialog } from "../OtherValueDialog";
import { createDescriptionSchema, PRODUCT_DESCRIPTION_MAX } from "./productDescription";

import styles from "./AddProductDialog.module.scss";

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

const EMPTY: ProductValues = { name: "", category: "", category_other: "", description: "", price: "" };

type AddProductDialogProps = {
  open: boolean;
  profile: BrandProfile;
  products: BrandProduct[];
  saving: boolean;
  error?: string;
  /** Saves the product; the page closes the dialog once it is saved. */
  onSave: (write: BrandProductWrite) => void;
  onCancel: () => void;
};

// D04 · Add product: name, category (suggested from the name and the brand's accounts), price and
// description, in a dialog so each field has room.
export function AddProductDialog({
  open,
  profile,
  products,
  saving,
  error,
  onSave,
  onCancel,
}: AddProductDialogProps) {
  const formRef = useRef<HTMLFormElement>(null);
  const schema = useMemo(() => createProductSchema(products), [products]);
  const form = useForm<ProductValues>({ resolver: zodResolver(schema), defaultValues: EMPTY });
  const { reset, setValue } = form;

  // Suggested categories follow the product name being typed until the brand picks one.
  const [categoryPicked, setCategoryPicked] = useState(false);
  // "Other: type your own" opens a dialog to name the category.
  const [categoryDialog, setCategoryDialog] = useState(false);
  const categoryOther = form.watch("category_other");
  const typedName = form.watch("name");
  const suggestions = useMemo(
    () => suggestProductCategories(profile, typedName),
    [profile, typedName],
  );
  const topSuggestion = suggestions[0]?.category ?? "";
  useEffect(() => {
    if (open && !categoryPicked) setValue("category", topSuggestion);
  }, [open, categoryPicked, topSuggestion, setValue]);
  const suggestedValues = new Set(suggestions.map((entry) => entry.category));

  // Every time it opens, start from an empty product.
  useEffect(() => {
    if (open) {
      reset(EMPTY);
      setCategoryPicked(false);
    }
  }, [open, reset]);

  const submit = form.handleSubmit(
    (values) =>
      onSave({
        name: values.name.trim(),
        category:
          values.category === OTHER_CATEGORY ? values.category_other.trim() : values.category || null,
        description: values.description.trim() || null,
        price_inr: values.price ? Number(values.price.replace(/,/g, "")) : null,
        status: BrandProductStatus.Active,
      }),
    () => focusFirstInvalid(formRef.current),
  );

  return (
    <Dialog open={open} onOpenChange={(next) => !next && onCancel()}>
      <DialogContent className={styles.dialog}>
        <DialogHeader>
          <DialogTitle>{trans("brandSetup.products.addDialog.title")}</DialogTitle>
          <DialogDescription>{trans("brandSetup.products.addDialog.description")}</DialogDescription>
        </DialogHeader>

        <form
          ref={formRef}
          id="add-product-form"
          noValidate
          onSubmit={(event) => {
            event.stopPropagation();
            void submit(event);
          }}
        >
          <FieldGroup>
            <Controller
              control={form.control}
              name="name"
              render={({ field, fieldState }) => (
                <Field data-invalid={fieldState.invalid || undefined}>
                  <FieldLabel htmlFor="add-product-name">
                    {trans("brandSetup.products.name")}
                    <RequiredMark />
                  </FieldLabel>
                  <Input
                    id="add-product-name"
                    name={field.name}
                    value={field.value}
                    onChange={field.onChange}
                    onBlur={field.onBlur}
                    autoFocus
                    placeholder={trans("brandSetup.products.namePlaceholder")}
                    aria-invalid={fieldState.invalid || undefined}
                    aria-describedby="add-product-name-error"
                  />
                  <FormError id="add-product-name-error" message={fieldState.error?.message} />
                </Field>
              )}
            />

            <div className={styles.pair}>
              <Controller
                control={form.control}
                name="category"
                render={({ field }) => (
                  <Field>
                    <FieldLabel htmlFor="add-product-category">
                      {trans("brandSetup.products.category")}
                    </FieldLabel>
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
                      <SelectTrigger
                        id="add-product-category"
                        className={common.fullWidth}
                        aria-describedby="add-product-category-hint add-product-category-error"
                      >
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
                    <div id="add-product-category-hint">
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
                    </div>
                    <FormError
                      id="add-product-category-error"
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
                  </Field>
                )}
              />

              <Controller
                control={form.control}
                name="price"
                render={({ field, fieldState }) => (
                  <Field data-invalid={fieldState.invalid || undefined}>
                    <FieldLabel htmlFor="add-product-price">{trans("brandSetup.products.price")}</FieldLabel>
                    <InputGroup>
                      <InputGroupAddon>
                        <InputGroupText>₹</InputGroupText>
                      </InputGroupAddon>
                      <InputGroupInput
                        id="add-product-price"
                        name={field.name}
                        value={field.value}
                        onChange={field.onChange}
                        onBlur={field.onBlur}
                        inputMode="decimal"
                        placeholder={trans("brandSetup.products.pricePlaceholder")}
                        aria-invalid={fieldState.invalid || undefined}
                        aria-describedby="add-product-price-error"
                      />
                    </InputGroup>
                    <FormError id="add-product-price-error" message={fieldState.error?.message} />
                  </Field>
                )}
              />
            </div>

            <Controller
              control={form.control}
              name="description"
              render={({ field, fieldState }) => (
                <Field data-invalid={fieldState.invalid || undefined}>
                  <FieldLabel htmlFor="add-product-description">
                    {trans("brandSetup.products.descriptionLabel")}
                  </FieldLabel>
                  <Textarea
                    id="add-product-description"
                    name={field.name}
                    value={field.value}
                    onChange={field.onChange}
                    onBlur={field.onBlur}
                    rows={4}
                    className={styles.description}
                    placeholder={trans("brandSetup.products.descriptionPlaceholder")}
                    aria-invalid={fieldState.invalid || undefined}
                    aria-describedby="add-product-description-hint add-product-description-error"
                  />
                  <FieldDescription id="add-product-description-hint" className={styles.hintRow}>
                    <span>{trans("brandSetup.products.descriptionHint")}</span>
                    <span className={common.numeric}>
                      {trans("brandSetup.products.descriptionCount", {
                        count: field.value.length,
                        max: PRODUCT_DESCRIPTION_MAX,
                      })}
                    </span>
                  </FieldDescription>
                  <FormError id="add-product-description-error" message={fieldState.error?.message} />
                </Field>
              )}
            />

            {error ? (
              <Alert variant="destructive">
                <CircleAlert aria-hidden />
                <AlertDescription>{error}</AlertDescription>
              </Alert>
            ) : null}
          </FieldGroup>
        </form>

        <DialogFooter>
          <Button type="button" variant="outline" onClick={onCancel}>
            {trans("brandSetup.products.cancelRow")}
          </Button>
          <Button type="submit" form="add-product-form" disabled={saving}>
            {saving ? <Spinner /> : null}
            {saving ? trans("brandSetup.products.addDialog.saving") : trans("brandSetup.products.addDialog.save")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
