import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect, useMemo, useRef } from "react";
import { Controller, useForm } from "react-hook-form";
import { z as zod } from "zod";

import { FormError } from "@/components/FormError";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { trans } from "@/i18n";
import type { BrandProduct } from "@/services/Brands/types";
import common from "@/common.module.scss";
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";

import { createDescriptionSchema, PRODUCT_DESCRIPTION_MAX } from "./productDescription";

import styles from "./ProductDescriptionDialog.module.scss";

type ProductDescriptionDialogProps = {
  /** The product being described; null keeps the dialog closed. */
  product: BrandProduct | null;
  saving: boolean;
  error?: string;
  onSave: (description: string) => void;
  onCancel: () => void;
};

// D04: add or edit the description of a product already in the list.
export function ProductDescriptionDialog({
  product,
  saving,
  error,
  onSave,
  onCancel,
}: ProductDescriptionDialogProps) {
  const formRef = useRef<HTMLFormElement>(null);
  const schema = useMemo(() => zod.object({ description: createDescriptionSchema() }), []);
  const form = useForm<{ description: string }>({
    resolver: zodResolver(schema),
    defaultValues: { description: product?.description ?? "" },
  });
  const { reset } = form;

  // Start from the stored description each time the dialog opens.
  useEffect(() => {
    if (product) reset({ description: product.description ?? "" });
  }, [product, reset]);

  const submit = form.handleSubmit(
    (values) => onSave(values.description.trim()),
    () => focusFirstInvalid(formRef.current),
  );

  return (
    <Dialog open={product !== null} onOpenChange={(next) => !next && onCancel()}>
      <DialogContent className={styles.dialog}>
        <DialogHeader>
          <DialogTitle>
            {trans("brandSetup.products.descriptionDialog.title", { product: product?.name ?? "" })}
          </DialogTitle>
          <DialogDescription>{trans("brandSetup.products.descriptionDialog.description")}</DialogDescription>
        </DialogHeader>
        <form
          ref={formRef}
          id="product-description-form"
          noValidate
          className={common.stackMedium}
          onSubmit={(event) => {
            // The dialog sits inside the page's product form in the React tree.
            event.stopPropagation();
            void submit(event);
          }}
        >
          <Controller
            control={form.control}
            name="description"
            render={({ field, fieldState }) => (
              <Field data-invalid={fieldState.invalid || undefined}>
                <FieldLabel htmlFor="product-description-value">
                  {trans("brandSetup.products.descriptionLabel")}
                </FieldLabel>
                <Textarea
                  id="product-description-value"
                  name={field.name}
                  value={field.value}
                  onChange={field.onChange}
                  onBlur={field.onBlur}
                  autoFocus
                  rows={5}
                  className={styles.textarea}
                  placeholder={trans("brandSetup.products.descriptionPlaceholder")}
                  aria-invalid={fieldState.invalid || undefined}
                  aria-describedby="product-description-hint product-description-error"
                />
                <FieldDescription id="product-description-hint" className={styles.hintRow}>
                  <span>{trans("brandSetup.products.descriptionHint")}</span>
                  <span className={common.numeric}>
                    {trans("brandSetup.products.descriptionCount", {
                      count: field.value.length,
                      max: PRODUCT_DESCRIPTION_MAX,
                    })}
                  </span>
                </FieldDescription>
                <FormError
                  id="product-description-error"
                  message={fieldState.error?.message ?? error}
                />
              </Field>
            )}
          />
        </form>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onCancel}>
            {trans("brandSetup.products.descriptionDialog.cancel")}
          </Button>
          <Button type="submit" form="product-description-form" disabled={saving}>
            {saving ? <Spinner /> : null}
            {saving
              ? trans("brandSetup.products.descriptionDialog.saving")
              : trans("brandSetup.products.descriptionDialog.save")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
