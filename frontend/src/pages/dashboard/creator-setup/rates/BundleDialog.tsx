import { zodResolver } from "@hookform/resolvers/zod";
import { Minus, Plus } from "lucide-react";
import { useMemo, useRef } from "react";
import { Controller, useForm } from "react-hook-form";
import { z as zod } from "zod";

import { FormError } from "@/components/FormError";
import { RequiredMark } from "@/components/RequiredMark";
import { PlatformIcon } from "@/components/PlatformIcon";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Field, FieldDescription, FieldLabel, FieldTitle } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import {
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
  InputGroupText,
} from "@/components/ui/input-group";
import { Separator } from "@/components/ui/separator";
import { trans } from "@/i18n";
import type { RateBundle } from "@/services/Creators/types";
import { formatCurrency } from "@/utils/formatCurrency";
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import {
  bundleItemised,
  bundleSummary,
  parseAmount,
  type PricedRow,
  savingPercent,
} from "./ratesForm";

import styles from "./BundleDialog.module.scss";

const MAX_QUANTITY = 10;

function createBundleSchema() {
  return zod
    .object({
      name: zod.string().trim().max(60),
      items: zod.array(zod.object({ rate_key: zod.string(), quantity: zod.number().int().min(0) })),
      price_inr: zod.number().int().positive().nullable(),
    })
    .superRefine((values, context) => {
      if (values.items.reduce((sum, item) => sum + item.quantity, 0) < 2) {
        context.addIssue({
          code: "custom",
          path: ["items"],
          message: trans("creatorSetup.bundle.validation.itemsRequired"),
        });
      }
      if (!values.price_inr) {
        context.addIssue({
          code: "custom",
          path: ["price_inr"],
          message: trans("creatorSetup.bundle.validation.priceRequired"),
        });
      }
    });
}

type BundleValues = zod.infer<ReturnType<typeof createBundleSchema>>;

type BundleDialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Editing an existing bundle; leave out to add one. */
  bundle?: RateBundle;
  rows: PricedRow[];
  onSave: (bundle: RateBundle) => void;
};

// Add or edit a bundle: pick formats and quantities, then one price for the set.
export function BundleDialog({ open, onOpenChange, bundle, rows, onSave }: BundleDialogProps) {
  const formRef = useRef<HTMLFormElement>(null);
  const schema = useMemo(createBundleSchema, []);
  const form = useForm<BundleValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      name: bundle?.name ?? "",
      items: rows.map((row) => ({
        rate_key: row.key,
        quantity: bundle?.items.find((item) => item.rate_key === row.key)?.quantity ?? 0,
      })),
      price_inr: bundle?.price_inr ?? null,
    },
  });
  const { control, watch } = form;

  const items = watch("items");
  const price = watch("price_inr");
  const itemised = bundleItemised({ items }, rows);
  const autoName = bundleSummary({ items }, rows);
  const saving = price ? savingPercent(price, itemised) : 0;

  const submit = form.handleSubmit(
    (values) => {
      const chosen = values.items.filter((item) => item.quantity > 0);
      onSave({
        id: bundle?.id ?? crypto.randomUUID(),
        name: values.name || bundleSummary({ items: chosen }, rows),
        items: chosen,
        price_inr: values.price_inr ?? 0,
        active: bundle?.active ?? true,
      });
      onOpenChange(false);
    },
    () => focusFirstInvalid(formRef.current),
  );

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className={styles.dialog}>
        <DialogHeader>
          <DialogTitle>
            {bundle
              ? trans("creatorSetup.bundle.editTitle")
              : trans("creatorSetup.bundle.addTitle")}
          </DialogTitle>
          <DialogDescription>{trans("creatorSetup.bundle.description")}</DialogDescription>
        </DialogHeader>

        <form ref={formRef} id="bundle-form" onSubmit={submit} noValidate className={styles.form}>
          <Controller
            control={control}
            name="name"
            render={({ field }) => (
              <Field>
                <FieldLabel htmlFor="bundle-name">{trans("creatorSetup.bundle.name")}</FieldLabel>
                <Input
                  id="bundle-name"
                  name={field.name}
                  value={field.value}
                  onChange={field.onChange}
                  onBlur={field.onBlur}
                  placeholder={trans("creatorSetup.bundle.namePlaceholder")}
                  aria-describedby="bundle-name-hint"
                />
                <FieldDescription id="bundle-name-hint">
                  {trans("creatorSetup.bundle.nameHint", {
                    auto: autoName || trans("creatorSetup.bundle.namePlaceholder"),
                  })}
                </FieldDescription>
              </Field>
            )}
          />

          <Controller
            control={control}
            name="items"
            render={({ field, fieldState }) => (
              <Field data-invalid={fieldState.invalid || undefined}>
                <FieldTitle>
                  {trans("creatorSetup.bundle.items")}
                  <RequiredMark />
                </FieldTitle>
                <ul className={styles.items}>
                  {rows.map((row, index) => {
                    const quantity = field.value[index]?.quantity ?? 0;
                    const setQuantity = (next: number) =>
                      field.onChange(
                        field.value.map((item, position) =>
                          position === index ? { ...item, quantity: next } : item,
                        ),
                      );
                    return (
                      <li
                        key={row.key}
                        className={mergeClassProp(styles.item, quantity > 0 && styles.itemChosen)}
                      >
                        {row.platform ? <PlatformIcon platform={row.platform} /> : null}
                        <span className={common.textColumn}>
                          <span className={styles.itemName}>{row.label}</span>
                          <span className={common.hint}>
                            {row.amount
                              ? trans("creatorSetup.bundle.each", {
                                  amount: formatCurrency(row.amount),
                                })
                              : trans("creatorSetup.bundle.noPriceYet")}
                          </span>
                        </span>
                        <div className={styles.stepper}>
                          <Button
                            type="button"
                            variant="outline"
                            size="icon-sm"
                            disabled={quantity === 0}
                            onClick={() => setQuantity(quantity - 1)}
                            aria-label={trans("creatorSetup.bundle.decrease", {
                              format: row.label,
                            })}
                          >
                            <Minus />
                          </Button>
                          <span
                            className={styles.quantity}
                            aria-live="polite"
                          >
                            {trans("creatorSetup.bundle.quantity", { quantity })}
                          </span>
                          <Button
                            type="button"
                            variant="outline"
                            size="icon-sm"
                            disabled={quantity >= MAX_QUANTITY}
                            onClick={() => setQuantity(quantity + 1)}
                            aria-label={trans("creatorSetup.bundle.increase", {
                              format: row.label,
                            })}
                          >
                            <Plus />
                          </Button>
                        </div>
                      </li>
                    );
                  })}
                </ul>
                <FormError id="bundle-items-error" message={fieldState.error?.message} />
              </Field>
            )}
          />

          <Separator />

          <div className={styles.totals}>
            <div className={styles.itemisedTotal}>
              <span className={common.mutedText}>
                {trans("creatorSetup.bundle.itemisedTotal")}
              </span>
              <span className={styles.itemisedAmount}>
                {formatCurrency(itemised)}
              </span>
            </div>
            <Controller
              control={control}
              name="price_inr"
              render={({ field, fieldState }) => (
                <Field data-invalid={fieldState.invalid || undefined}>
                  <FieldLabel htmlFor="bundle-price">
                    {trans("creatorSetup.bundle.price")}
                    <RequiredMark />
                  </FieldLabel>
                  <InputGroup>
                    <InputGroupAddon>
                      <InputGroupText>₹</InputGroupText>
                    </InputGroupAddon>
                    <InputGroupInput
                      id="bundle-price"
                      inputMode="numeric"
                      name={field.name}
                      value={field.value ?? ""}
                      onChange={(event) => field.onChange(parseAmount(event.target.value))}
                      onBlur={field.onBlur}
                      aria-invalid={fieldState.invalid || undefined}
                      aria-describedby="bundle-price-error bundle-saving"
                    />
                    {saving ? (
                      <InputGroupAddon align="inline-end">
                        <Badge className={common.badgeSuccess}>
                          {trans("creatorSetup.rates.saves", { percent: saving })}
                        </Badge>
                      </InputGroupAddon>
                    ) : null}
                  </InputGroup>
                  <FormError id="bundle-price-error" message={fieldState.error?.message} />
                </Field>
              )}
            />
          </div>
          <p
            id="bundle-saving"
            className={mergeClassProp(styles.savingNote, saving && styles.savingNoteGood)}
          >
            {saving
              ? trans("creatorSetup.bundle.saving", { percent: saving })
              : trans("creatorSetup.bundle.noSaving")}
          </p>
        </form>

        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            {trans("creatorSetup.bundle.cancel")}
          </Button>
          <Button type="submit" form="bundle-form">
            {trans("creatorSetup.bundle.save")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
