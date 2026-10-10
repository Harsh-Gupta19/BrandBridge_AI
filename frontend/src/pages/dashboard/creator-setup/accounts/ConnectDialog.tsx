import { zodResolver } from "@hookform/resolvers/zod";
import { Circle, CircleAlert, CircleCheck, CircleX, ShieldCheck } from "lucide-react";
import { useMemo, useRef } from "react";
import { Controller, useForm } from "react-hook-form";
import { z as zod } from "zod";

import { FormError } from "@/components/FormError";
import { PlatformIcon } from "@/components/PlatformIcon";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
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
import {
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
  InputGroupText,
} from "@/components/ui/input-group";
import { Progress } from "@/components/ui/progress";
import { Spinner } from "@/components/ui/spinner";
import { audienceText, platformName } from "@/features/creators/setup/catalog";
import {
  ConnectPhase,
  connectPercent,
  type ConnectState,
  useSocialConnect,
} from "@/features/creators/setup/useSocialConnect";
import { trans } from "@/i18n";
import { cn } from "@/lib/utils";
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";
import { type CreatorProfile, Platform } from "@/services/Creators/types";
import { ConnectionMode, ConnectionStage } from "@/services/Integrations/types";

function createHandleSchema(platform: Platform, required: boolean) {
  const name = platformName(platform);
  const handle = zod
    .string()
    .trim()
    .refine((value) => !value || /^@?[A-Za-z0-9._-]{1,60}$/.test(value), {
      message: trans("creatorSetup.connect.dialog.validation.handleInvalid"),
    });
  return zod.object({
    handle: required
      ? handle.refine((value) => value.length > 0, {
          message: trans("creatorSetup.connect.dialog.validation.handleRequired", {
            platform: name,
          }),
        })
      : handle,
  });
}

type HandleValues = zod.infer<ReturnType<typeof createHandleSchema>>;

type ConnectDialogProps = {
  platform: Platform;
  mode: ConnectionMode;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  profile: CreatorProfile | null;
  defaultHandle?: string;
  onConnected: (profile: CreatorProfile) => void;
};

// Connect one platform: ask for the handle, then show each stage while we read the account.
// The page mounts a fresh dialog (keyed) for every connect, so it always starts at the handle.
export function ConnectDialog({
  platform,
  mode,
  open,
  onOpenChange,
  profile,
  defaultHandle = "",
  onConnected,
}: ConnectDialogProps) {
  const name = platformName(platform);
  const isLookup = mode === ConnectionMode.PublicLookup;
  // Instagram confirms the handle at sign-in; YouTube and Bluesky need it to find the account.
  const handleRequired = isLookup || platform !== Platform.Instagram;
  const formRef = useRef<HTMLFormElement>(null);

  const { state, start, reset } = useSocialConnect({ platform, profile, onSaved: onConnected });
  const schema = useMemo(
    () => createHandleSchema(platform, handleRequired),
    [platform, handleRequired],
  );
  const form = useForm<HandleValues>({
    resolver: zodResolver(schema),
    defaultValues: { handle: defaultHandle },
  });

  const close = () => {
    reset();
    onOpenChange(false);
  };

  const submit = form.handleSubmit(
    (values) => void start(values.handle, mode),
    () => focusFirstInvalid(formRef.current),
  );

  const busy = state.phase === ConnectPhase.Connecting || state.phase === ConnectPhase.Saving;
  const handleId = `connect-${platform}-handle`;
  const handleError = form.formState.errors.handle?.message;

  return (
    <Dialog open={open} onOpenChange={(next) => (next ? onOpenChange(true) : close())}>
      <DialogContent className="sm:max-w-md" showCloseButton={!busy}>
        <DialogHeader className="flex-row items-center gap-3">
          <PlatformIcon platform={platform} variant="tile" size="lg" />
          <div className="grid gap-1">
            <DialogTitle>
              {busy
                ? trans("creatorSetup.connect.dialog.progressTitle", { platform: name })
                : isLookup
                  ? trans("creatorSetup.connect.dialog.lookupTitle", { platform: name })
                  : trans("creatorSetup.connect.dialog.title", { platform: name })}
            </DialogTitle>
            <DialogDescription>
              {busy
                ? trans("creatorSetup.connect.dialog.progressDescription")
                : isLookup
                  ? trans("creatorSetup.connect.dialog.lookupDescription", { platform: name })
                  : trans("creatorSetup.connect.dialog.description", { platform: name })}
            </DialogDescription>
          </div>
        </DialogHeader>

        {state.phase === ConnectPhase.Idle ? (
          <form
            ref={formRef}
            id={`${handleId}-form`}
            onSubmit={submit}
            noValidate
            className="grid gap-4"
          >
            <Controller
              control={form.control}
              name="handle"
              render={({ field, fieldState }) => (
                <Field data-invalid={fieldState.invalid || undefined}>
                  <FieldLabel htmlFor={handleId}>
                    {handleRequired
                      ? trans("creatorSetup.connect.dialog.handle", { platform: name })
                      : trans("creatorSetup.connect.dialog.handleOptional", { platform: name })}
                  </FieldLabel>
                  <InputGroup>
                    <InputGroupAddon>
                      <InputGroupText>@</InputGroupText>
                    </InputGroupAddon>
                    <InputGroupInput
                      id={handleId}
                      name={field.name}
                      value={field.value}
                      onChange={field.onChange}
                      onBlur={field.onBlur}
                      autoComplete="off"
                      autoFocus
                      placeholder={trans("creatorSetup.connect.dialog.handlePlaceholder")}
                      aria-invalid={fieldState.invalid || undefined}
                      aria-describedby={`${handleId}-hint ${handleId}-error`}
                    />
                  </InputGroup>
                  {!isLookup ? (
                    <FieldDescription id={`${handleId}-hint`}>
                      {trans("creatorSetup.connect.dialog.handleHint")}
                    </FieldDescription>
                  ) : null}
                  <FormError id={`${handleId}-error`} message={handleError} />
                </Field>
              )}
            />
            <div className="grid gap-2 rounded-lg bg-muted/60 p-3 text-xs">
              <p className="flex items-start gap-2">
                <ShieldCheck className="mt-0.5 size-3.5 text-success" aria-hidden />
                <span>
                  <span className="font-semibold">
                    {trans("creatorSetup.connect.rail.readLabel")}:{" "}
                  </span>
                  {trans("creatorSetup.connect.rail.read")}
                </span>
              </p>
              <p className="flex items-start gap-2">
                <CircleX className="mt-0.5 size-3.5 text-muted-foreground" aria-hidden />
                <span>
                  <span className="font-semibold">
                    {trans("creatorSetup.connect.rail.neverLabel")}:{" "}
                  </span>
                  {trans("creatorSetup.connect.rail.never")}
                </span>
              </p>
            </div>
          </form>
        ) : null}

        {busy ? <ConnectProgress state={state} platform={platform} mode={mode} /> : null}

        {state.phase === ConnectPhase.Done && state.account ? (
          <div className="grid justify-items-center gap-2 py-4 text-center">
            <CircleCheck className="size-10 text-success" aria-hidden />
            <p className="font-heading text-base font-semibold">
              {trans("creatorSetup.connect.dialog.doneTitle", { platform: name })}
            </p>
            <p className="text-sm text-muted-foreground">
              {trans("creatorSetup.connect.dialog.doneDescription", {
                handle: state.account.handle,
                audience: audienceText(platform, state.account.metrics.followers),
                count: state.account.content_items.length,
              })}
            </p>
          </div>
        ) : null}

        {state.phase === ConnectPhase.Failed || state.phase === ConnectPhase.Cancelled ? (
          <Alert variant="destructive">
            <CircleAlert aria-hidden />
            <AlertTitle>
              {state.phase === ConnectPhase.Failed
                ? trans("creatorSetup.connect.dialog.failedTitle", { platform: name })
                : trans("creatorSetup.connect.dialog.cancelledTitle")}
            </AlertTitle>
            <AlertDescription>
              {state.phase === ConnectPhase.Failed
                ? state.error
                : trans("creatorSetup.connect.dialog.cancelledDescription", { platform: name })}
            </AlertDescription>
          </Alert>
        ) : null}

        <DialogFooter>
          {state.phase === ConnectPhase.Idle ? (
            <>
              <Button type="button" variant="outline" onClick={close}>
                {trans("creatorSetup.connect.dialog.cancel")}
              </Button>
              <Button type="submit" form={`${handleId}-form`}>
                {isLookup
                  ? trans("creatorSetup.connect.dialog.continueLookup")
                  : trans("creatorSetup.connect.dialog.continueOAuth", { platform: name })}
              </Button>
            </>
          ) : null}
          {busy ? (
            <Button type="button" variant="outline" onClick={close}>
              {trans("creatorSetup.connect.dialog.cancel")}
            </Button>
          ) : null}
          {state.phase === ConnectPhase.Done ? (
            <Button type="button" onClick={close}>
              {trans("creatorSetup.connect.dialog.done")}
            </Button>
          ) : null}
          {state.phase === ConnectPhase.Failed || state.phase === ConnectPhase.Cancelled ? (
            <>
              <Button type="button" variant="outline" onClick={close}>
                {trans("creatorSetup.connect.dialog.cancel")}
              </Button>
              <Button type="button" onClick={reset}>
                {trans("creatorSetup.connect.dialog.tryAgain")}
              </Button>
            </>
          ) : null}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

const STAGE_ORDER = [
  ConnectionStage.Authorizing,
  ConnectionStage.ReadingProfile,
  ConnectionStage.ReadingPosts,
];

function ConnectProgress({
  state,
  platform,
  mode,
}: {
  state: ConnectState;
  platform: Platform;
  mode: ConnectionMode;
}) {
  const name = platformName(platform);
  const percent = connectPercent(state);
  const current =
    state.phase === ConnectPhase.Saving
      ? 3
      : STAGE_ORDER.indexOf(state.stage ?? ConnectionStage.Authorizing);
  const posts = { read: state.postsRead, total: state.postsTotal || 30 };

  const rows = [
    ...(mode === ConnectionMode.OAuth
      ? [
          {
            index: 0,
            active: trans("creatorSetup.connect.dialog.stages.authorizing", { platform: name }),
            done: trans("creatorSetup.connect.dialog.stages.authorized"),
          },
        ]
      : []),
    {
      index: 1,
      active: trans("creatorSetup.connect.dialog.stages.profile"),
      done:
        mode === ConnectionMode.OAuth
          ? trans("creatorSetup.connect.dialog.stages.profileDone")
          : trans("creatorSetup.connect.dialog.stages.found"),
    },
    {
      index: 2,
      active: trans("creatorSetup.connect.dialog.stages.posts", posts),
      done: trans("creatorSetup.connect.dialog.stages.postsDone", {
        read: posts.total,
        total: posts.total,
      }),
    },
    {
      index: 3,
      active: trans("creatorSetup.connect.dialog.stages.saving"),
      done: trans("creatorSetup.connect.dialog.stages.saved"),
    },
  ];

  return (
    <div className="grid gap-4" aria-live="polite">
      <div className="grid gap-1.5">
        <div className="flex items-center justify-between text-xs text-muted-foreground">
          <span>{name}</span>
          <span className="font-medium text-foreground tabular-nums">{percent}%</span>
        </div>
        <Progress
          value={percent}
          aria-label={trans("creatorSetup.connect.dialog.progressLabel")}
          className="h-2 *:data-[slot=progress-indicator]:bg-success"
        />
      </div>
      <ol className="grid gap-3">
        {rows.map((row) => {
          const status =
            row.index < current ? "done" : row.index === current ? "active" : "pending";
          return (
            <li key={row.index} className="grid gap-1.5">
              <span className="flex items-center gap-2.5 text-sm">
                {status === "done" ? (
                  <CircleCheck className="size-4 text-success" aria-hidden />
                ) : status === "active" ? (
                  <Spinner className="text-primary" />
                ) : (
                  <Circle className="size-4 text-muted-foreground" aria-hidden />
                )}
                <span
                  className={cn(
                    status === "pending" && "text-muted-foreground",
                    status === "active" && "font-medium",
                  )}
                >
                  {status === "done" ? row.done : row.active}
                </span>
              </span>
              {row.index === 2 && status === "active" ? (
                <Progress
                  value={(posts.read / posts.total) * 100}
                  aria-hidden
                  className="ml-6.5 h-1 w-auto"
                />
              ) : null}
            </li>
          );
        })}
      </ol>
    </div>
  );
}
