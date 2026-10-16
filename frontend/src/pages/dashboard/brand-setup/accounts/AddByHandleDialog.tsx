import { zodResolver } from "@hookform/resolvers/zod";
import { CircleAlert, Info } from "lucide-react";
import { useMemo, useRef } from "react";
import { Controller, useForm } from "react-hook-form";
import { z as zod } from "zod";

import { FormError } from "@/components/FormError";
import { RequiredMark } from "@/components/RequiredMark";
import { PlatformIcon } from "@/components/PlatformIcon";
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
import { Field, FieldLabel } from "@/components/ui/field";
import {
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
  InputGroupText,
} from "@/components/ui/input-group";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { Spinner } from "@/components/ui/spinner";
import { platformName } from "@/features/creators/setup/catalog";
import { BRAND_PLATFORMS } from "@/features/brands/setup/catalog";
import { saveBrand } from "@/features/brands/setup/useBrandSetup";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { brandService } from "@/services/Brands/brandService";
import { type BrandProfile, BrandSetupStep } from "@/services/Brands/types";
import { Platform } from "@/services/Creators/types";
import common from "@/common.module.scss";
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";

import styles from "./AddByHandleDialog.module.scss";

function createSchema() {
  return zod.object({
    platform: zod.nativeEnum(Platform),
    handle: zod
      .string()
      .trim()
      .min(1, trans("brandSetup.connect.handleDialog.handleRequired"))
      .regex(/^@?[A-Za-z0-9._-]{1,60}$/, trans("creatorSetup.connect.dialog.validation.handleInvalid")),
  });
}

type Values = zod.infer<ReturnType<typeof createSchema>>;

type AddByHandleDialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  profile: BrandProfile | null;
  onAdded: (profile: BrandProfile, platform: Platform) => void;
};

// D01 "Add by handle instead": no sign-in. YouTube and Bluesky are looked up publicly; Instagram
// is saved with the handle only and shows without a tick.
export function AddByHandleDialog({ open, onOpenChange, profile, onAdded }: AddByHandleDialogProps) {
  const formRef = useRef<HTMLFormElement>(null);
  const schema = useMemo(createSchema, []);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { platform: Platform.YouTube, handle: "" },
  });
  const platform = form.watch("platform");

  const add = useApi(
    async (signal, values: Values) => {
      // The account needs a brand to belong to: create an empty one first if there is none.
      const brand =
        profile ??
        (await saveBrand(signal, null, { setup_step: BrandSetupStep.ConnectAccounts })).data;
      return brandService.addByHandle(signal, brand.id, {
        platform: values.platform,
        handle: values.handle.replace(/^@/, ""),
      });
    },
    {
      onSuccess: (saved) => {
        onAdded(saved, form.getValues("platform"));
        form.reset();
        onOpenChange(false);
      },
    },
  );

  const submit = form.handleSubmit(
    (values) => void add.execute(values),
    () => focusFirstInvalid(formRef.current),
  );

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) add.reset();
        onOpenChange(next);
      }}
    >
      <DialogContent className={styles.dialog}>
        <DialogHeader>
          <DialogTitle>{trans("brandSetup.connect.handleDialog.title")}</DialogTitle>
          <DialogDescription>{trans("brandSetup.connect.handleDialog.description")}</DialogDescription>
        </DialogHeader>
        <form ref={formRef} id="add-by-handle" onSubmit={submit} noValidate className={common.stackMedium}>
          <Controller
            control={form.control}
            name="platform"
            render={({ field }) => (
              <Field>
                <FieldLabel>{trans("brandSetup.connect.handleDialog.platform")}</FieldLabel>
                <ToggleGroup
                  type="single"
                  variant="outline"
                  value={field.value}
                  onValueChange={(value) => value && field.onChange(value)}
                  className={styles.platforms}
                >
                  {BRAND_PLATFORMS.map((info) => (
                    <ToggleGroupItem key={info.platform} value={info.platform}>
                      <PlatformIcon platform={info.platform} size="sm" />
                      {platformName(info.platform)}
                    </ToggleGroupItem>
                  ))}
                </ToggleGroup>
              </Field>
            )}
          />
          <Controller
            control={form.control}
            name="handle"
            render={({ field, fieldState }) => (
              <Field data-invalid={fieldState.invalid || undefined}>
                <FieldLabel htmlFor="brand-handle">
                  {trans("brandSetup.connect.handleDialog.handle")}
                  <RequiredMark />
                </FieldLabel>
                <InputGroup>
                  <InputGroupAddon>
                    <InputGroupText>@</InputGroupText>
                  </InputGroupAddon>
                  <InputGroupInput
                    id="brand-handle"
                    name={field.name}
                    value={field.value}
                    onChange={field.onChange}
                    onBlur={field.onBlur}
                    autoComplete="off"
                    placeholder={trans("creatorSetup.connect.dialog.handlePlaceholder")}
                    aria-invalid={fieldState.invalid || undefined}
                    aria-describedby="brand-handle-error"
                  />
                </InputGroup>
                <FormError id="brand-handle-error" message={fieldState.error?.message} />
              </Field>
            )}
          />
          {platform === Platform.Instagram ? (
            <Alert className={common.calloutMuted}>
              <Info aria-hidden />
              <AlertDescription>{trans("brandSetup.connect.handleDialog.instagramNote")}</AlertDescription>
            </Alert>
          ) : null}
          {add.error ? (
            <Alert variant="destructive">
              <CircleAlert aria-hidden />
              <AlertDescription>{add.error.message}</AlertDescription>
            </Alert>
          ) : null}
        </form>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            {trans("creatorSetup.connect.dialog.cancel")}
          </Button>
          <Button type="submit" form="add-by-handle" disabled={add.isLoading}>
            {add.isLoading ? (
              <>
                <Spinner />
                {trans("brandSetup.connect.handleDialog.adding")}
              </>
            ) : (
              trans("brandSetup.connect.handleDialog.submit")
            )}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
