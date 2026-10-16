import { zodResolver } from "@hookform/resolvers/zod";
import { Circle, CircleAlert, CircleCheck, CircleX, ShieldCheck } from "lucide-react";
import { useEffect, useMemo, useRef } from "react";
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
  type BrandConnect,
  ConnectPhase,
  connectPercent,
  type ConnectState,
  useSocialConnect,
} from "@/features/creators/setup/useSocialConnect";
import { trans } from "@/i18n";
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";
import { type CreatorProfile, Platform } from "@/services/Creators/types";
import {
  ConnectionMode,
  ConnectionStage,
  type OAuthCompleteRequest,
} from "@/services/Integrations/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./ConnectDialog.module.scss";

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
  /** Set when the platform has just sent the creator back here after signing in. */
  oauthReturn?: OAuthCompleteRequest | null;
  onConnected: (profile: CreatorProfile) => void;
  /**
   * Brand setup (D01) reuses this dialog. A brand account is read for its profile and follower
   * count only, so the posts step is left out, and `access` replaces the creator's "We read /
   * We never" lines. Creators leave it out.
   */
  brand?: BrandConnect & { access: { read: string; never: string } };
};

// Connect one platform: ask for the handle, then show each stage while we read the account.
// The dialog has its own URL (/dashboard/setup/creator/accounts/connect/{platform}); Instagram
// and YouTube send the creator back to it after sign-in, and the dialog picks up from there.
// The page mounts a fresh dialog (keyed) for every connect, so it always starts at the handle.
export function ConnectDialog({
  platform,
  mode,
  open,
  onOpenChange,
  profile,
  defaultHandle = "",
  oauthReturn = null,
  onConnected,
  brand,
}: ConnectDialogProps) {
  const name = platformName(platform);
  const isLookup = mode === ConnectionMode.PublicLookup;
  // Instagram confirms the handle at sign-in; YouTube and Bluesky need it to find the account.
  const handleRequired = isLookup || platform !== Platform.Instagram;
  const formRef = useRef<HTMLFormElement>(null);

  const { state, start, resume, reset, openTab, reopenTab } = useSocialConnect({
    platform,
    profile,
    onSaved: onConnected,
    brand,
  });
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

  // Back from the platform's sign-in page: finish connecting without asking again.
  useEffect(() => {
    if (oauthReturn) void resume(oauthReturn);
  }, [oauthReturn, resume]);

  const submit = form.handleSubmit(
    (values) => void start(values.handle, mode),
    () => {
      reset();
      focusFirstInvalid(formRef.current);
    },
  );

  // Open the sign-in tab inside the click itself; a tab opened after the API answers is
  // treated as an unrequested pop-up and blocked. Only when the handle will pass validation.
  const onSubmitClick = () => {
    const handle = form.getValues("handle").trim();
    if (!isLookup && (!handleRequired || handle) && /^@?[A-Za-z0-9._-]{0,60}$/.test(handle)) {
      openTab();
    }
  };

  const busy =
    state.phase === ConnectPhase.Redirecting ||
    state.phase === ConnectPhase.Connecting ||
    state.phase === ConnectPhase.Saving;
  const handleId = `connect-${platform}-handle`;
  const handleError = form.formState.errors.handle?.message;

  return (
    <Dialog open={open} onOpenChange={(next) => (next ? onOpenChange(true) : close())}>
      <DialogContent className={styles.dialog} showCloseButton={!busy}>
        <DialogHeader className={styles.header}>
          <PlatformIcon platform={platform} variant="tile" size="lg" />
          <div className={common.stackTight}>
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
            className={common.stackMedium}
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
            <div className={styles.access}>
              <p className={styles.accessLine}>
                <ShieldCheck className={mergeClassProp(styles.accessIcon, styles.accessIconRead)} aria-hidden />
                <span>
                  <span className={styles.accessLabel}>
                    {trans("creatorSetup.connect.rail.readLabel")}:{" "}
                  </span>
                  {brand ? brand.access.read : trans("creatorSetup.connect.rail.read")}
                </span>
              </p>
              <p className={styles.accessLine}>
                <CircleX className={styles.accessIcon} aria-hidden />
                <span>
                  <span className={styles.accessLabel}>
                    {trans("creatorSetup.connect.rail.neverLabel")}:{" "}
                  </span>
                  {brand ? brand.access.never : trans("creatorSetup.connect.rail.never")}
                </span>
              </p>
            </div>
          </form>
        ) : null}

        {busy ? (
          <ConnectProgress
            state={state}
            platform={platform}
            mode={mode}
            onReopen={reopenTab}
            profileOnly={Boolean(brand)}
          />
        ) : null}

        {state.phase === ConnectPhase.HandedBack ? (
          <div className={styles.outcome} role="status">
            <CircleCheck className={styles.outcomeIcon} aria-hidden />
            <p className={styles.outcomeTitle}>
              {trans("creatorSetup.connect.dialog.handedBackTitle", { platform: name })}
            </p>
            <p className={common.mutedText}>
              {trans("creatorSetup.connect.dialog.handedBackDescription")}
            </p>
          </div>
        ) : null}

        {state.phase === ConnectPhase.Done ? (
          <div className={styles.outcome}>
            <CircleCheck className={styles.outcomeIcon} aria-hidden />
            <p className={styles.outcomeTitle}>
              {trans("creatorSetup.connect.dialog.doneTitle", { platform: name })}
            </p>
            <p className={common.mutedText}>
              {brand
                ? trans("brandSetup.connect.dialog.doneDescription", {
                    handle: state.preview?.handle ?? "",
                    audience: audienceText(platform, state.preview?.followers ?? null),
                  })
                : trans("creatorSetup.connect.dialog.doneDescription", {
                    handle: state.preview?.handle ?? "",
                    audience: audienceText(platform, state.preview?.followers ?? null),
                    count: state.postsRead,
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
                : (state.error ??
                  trans("creatorSetup.connect.dialog.cancelledDescription", { platform: name }))}
            </AlertDescription>
          </Alert>
        ) : null}

        <DialogFooter>
          {state.phase === ConnectPhase.Idle ? (
            <>
              <Button type="button" variant="outline" onClick={close}>
                {trans("creatorSetup.connect.dialog.cancel")}
              </Button>
              <Button type="submit" form={`${handleId}-form`} onClick={onSubmitClick}>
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
          {state.phase === ConnectPhase.HandedBack ? (
            <Button type="button" onClick={() => window.close()}>
              {trans("creatorSetup.connect.dialog.closeTab")}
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
  onReopen,
  profileOnly = false,
}: {
  state: ConnectState;
  platform: Platform;
  mode: ConnectionMode;
  onReopen: () => void;
  /** Brand accounts: profile and followers only, no posts step. */
  profileOnly?: boolean;
}) {
  const name = platformName(platform);
  const percent = connectPercent(state);
  const current =
    state.phase === ConnectPhase.Saving
      ? 3
      : STAGE_ORDER.indexOf(state.stage ?? ConnectionStage.Authorizing);
  const posts = { read: state.postsRead, total: state.postsTotal };
  const found = state.preview?.handle ? `@${state.preview.handle}` : name;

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
          : trans("creatorSetup.connect.dialog.stages.foundAccount", { account: found }),
    },
    {
      index: 2,
      active: posts.total
        ? trans("creatorSetup.connect.dialog.stages.posts", posts)
        : trans("creatorSetup.connect.dialog.stages.postsStarting"),
      done: trans("creatorSetup.connect.dialog.stages.postsDone", {
        read: posts.read,
        total: posts.total,
      }),
    },
    {
      index: 3,
      active: trans("creatorSetup.connect.dialog.stages.saving"),
      done: trans("creatorSetup.connect.dialog.stages.saved"),
    },
  ];

  // Brand accounts: no posts to read, and the brand wording for the profile and saving steps.
  const shown = profileOnly
    ? rows
        .filter((row) => row.index !== 2)
        .map((row) =>
          row.index === 1
            ? {
                ...row,
                active: trans("brandSetup.connect.dialog.profile"),
                done:
                  mode === ConnectionMode.OAuth
                    ? trans("brandSetup.connect.dialog.profileDone")
                    : row.done,
              }
            : row.index === 3
              ? { ...row, active: trans("brandSetup.connect.dialog.saving") }
              : row,
        )
    : rows;

  return (
    <div className={common.stackMedium} aria-live="polite">
      <div className={styles.progress}>
        <div className={styles.progressLabels}>
          <span>{name}</span>
          <span className={styles.progressPercent}>{percent}%</span>
        </div>
        <Progress
          value={percent}
          aria-label={trans("creatorSetup.connect.dialog.progressLabel")}
          className={common.successBar}
        />
        {state.message && state.phase === ConnectPhase.Connecting ? (
          <p className={common.hint}>{state.message}</p>
        ) : null}
      </div>
      <ol className={common.stack}>
        {shown.map((row) => {
          const status =
            row.index < current ? "done" : row.index === current ? "active" : "pending";
          return (
            <li key={row.index} className={styles.stage}>
              <span className={styles.stageLine}>
                {status === "done" ? (
                  <CircleCheck className={common.iconSuccess} aria-hidden />
                ) : status === "active" ? (
                  <Spinner className={styles.stageSpinner} />
                ) : (
                  <Circle className={common.iconMuted} aria-hidden />
                )}
                <span
                  className={mergeClassProp(
                    status === "pending" && styles.stagePending,
                    status === "active" && styles.stageActive,
                  )}
                >
                  {status === "done" ? row.done : row.active}
                </span>
              </span>
              {row.index === 0 &&
              status === "active" &&
              state.phase === ConnectPhase.Redirecting ? (
                <p className={styles.stageNote}>
                  {trans("creatorSetup.connect.dialog.redirectHint", { platform: name })}
                </p>
              ) : null}
              {row.index === 0 && status === "active" && state.signInUrl ? (
                <p className={styles.stageNote}>
                  {trans("creatorSetup.connect.dialog.tabHint", { platform: name })}{" "}
                  <Button
                    type="button"
                    variant="link"
                    size="sm"
                    className={styles.stageNoteLink}
                    onClick={onReopen}
                  >
                    {trans("creatorSetup.connect.dialog.reopenTab")}
                  </Button>
                </p>
              ) : null}
              {row.index === 2 && status === "active" && posts.total > 0 ? (
                <Progress
                  value={(posts.read / posts.total) * 100}
                  aria-hidden
                  className={styles.postsBar}
                />
              ) : null}
            </li>
          );
        })}
      </ol>
    </div>
  );
}
