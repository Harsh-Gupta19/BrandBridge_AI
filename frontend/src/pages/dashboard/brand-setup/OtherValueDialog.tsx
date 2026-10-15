import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect, useMemo, useRef } from "react";
import { Controller, useForm } from "react-hook-form";
import { z as zod } from "zod";

import { FormError } from "@/components/FormError";
import { RequiredMark } from "@/components/RequiredMark";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { trans } from "@/i18n";
import common from "@/common.module.scss";
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";

import styles from "./OtherValueDialog.module.scss";

type OtherValueDialogProps = {
  open: boolean;
  /** Distinguishes the field ids when two dialogs exist on one page. */
  id: string;
  title: string;
  description: string;
  label: string;
  placeholder: string;
  requiredMessage: string;
  maxLength: number;
  /** What the brand typed last time, to edit. */
  initialValue: string;
  onSave: (value: string) => void;
  onCancel: () => void;
};

function createSchema(requiredMessage: string, maxLength: number) {
  return zod.object({ value: zod.string().trim().min(1, requiredMessage).max(maxLength) });
}

// "Other" picked in a list (industry on D03, product category on D04): the brand names its own
// value here instead of in a text box under the list. Cancel leaves the list as it was.
export function OtherValueDialog({
  open,
  id,
  title,
  description,
  label,
  placeholder,
  requiredMessage,
  maxLength,
  initialValue,
  onSave,
  onCancel,
}: OtherValueDialogProps) {
  const formRef = useRef<HTMLFormElement>(null);
  const schema = useMemo(() => createSchema(requiredMessage, maxLength), [requiredMessage, maxLength]);
  const form = useForm<{ value: string }>({
    resolver: zodResolver(schema),
    defaultValues: { value: initialValue },
  });
  const { reset } = form;

  // Start from the last value each time the dialog opens.
  useEffect(() => {
    if (open) reset({ value: initialValue });
  }, [open, initialValue, reset]);

  const submit = form.handleSubmit(
    (values) => onSave(values.value.trim()),
    () => focusFirstInvalid(formRef.current),
  );

  return (
    <Dialog open={open} onOpenChange={(next) => !next && onCancel()}>
      <DialogContent className={styles.dialog}>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <form
          ref={formRef}
          id={`${id}-form`}
          noValidate
          className={common.stackMedium}
          onSubmit={(event) => {
            // The dialog sits inside the page's form in the React tree: don't submit that too.
            event.stopPropagation();
            void submit(event);
          }}
        >
          <Controller
            control={form.control}
            name="value"
            render={({ field, fieldState }) => (
              <Field data-invalid={fieldState.invalid || undefined}>
                <FieldLabel htmlFor={`${id}-value`}>
                  {label}
                  <RequiredMark />
                </FieldLabel>
                <Input
                  id={`${id}-value`}
                  name={field.name}
                  value={field.value}
                  onChange={field.onChange}
                  onBlur={field.onBlur}
                  autoFocus
                  maxLength={maxLength}
                  placeholder={placeholder}
                  aria-invalid={fieldState.invalid || undefined}
                  aria-describedby={`${id}-error`}
                />
                <FormError id={`${id}-error`} message={fieldState.error?.message} />
              </Field>
            )}
          />
        </form>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onCancel}>
            {trans("brandSetup.otherDialog.cancel")}
          </Button>
          <Button type="submit" form={`${id}-form`}>
            {trans("brandSetup.otherDialog.save")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
