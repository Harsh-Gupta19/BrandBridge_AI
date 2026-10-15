import { zodResolver } from "@hookform/resolvers/zod";
import { Circle, CircleAlert, CircleCheck, CircleX, FlaskConical, ShieldCheck } from "lucide-react";
import { useEffect, useMemo, useRef } from "react";
import { Controller, useForm } from "react-hook-form";
import { z as zod } from "zod";

import { FormError } from "@/components/FormError";
import { RequiredMark } from "@/components/RequiredMark";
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
import { audienceText, platformName } from "@/features/social/platforms";
import {
  ConnectPhase,
  connectPercent,
  type ConnectState,
  useSocialConnect,
} from "@/features/social/useSocialConnect";
import { env } from "@/config/env";
import { trans } from "@/i18n";
import {
  ConnectionMode,
  ConnectionStage,
  type OAuthCompleteRequest,
} from "@/services/Integrations/types";
import { Platform, type ProfileKind } from "@/services/Social/types";
import common from "@/common.module.scss";
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./ConnectDialog.module.scss";

function createHandleSchema(platform: Platform, required: boolean) {
  const name = platformName(platform);
  const handle = zod
    .string()
    .trim()
    .refine((value) => !value || /^@?[A-Za-z0-9._-]{1,60}$/.test(value), {
      message: trans("social.dialog.validation.handleInvalid"),
    });
  return zod.object({
    handle: required
      ? handle.refine((value) => value.length > 0, {
          message: trans("social.dialog.validation.handleRequired", { platform: name }),
        })
      : handle,
  });
}

type HandleValues = zod.infer<ReturnType<typeof createHandleSchema>>;

export type ConnectDialogProps<TProfile> = {
  platform: Platform;
  mode: ConnectionMode;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  profileKind: ProfileKind;
  /** The profile the account goes on; `null` until the first save creates it. */
  profileId: string | null;
  /** Saves the finished connection to the profile (see useSocialConnect). */
  save: (signal: AbortSignal, connectionId: string) => Promise<TProfile>;
  onConnected: (profile: TProfile) => void;
  defaultHandle?: string;
  /** Set when the platform has just sent the user back here after signing in. */
  oauthReturn?: OAuthCompleteRequest | null;
  /**
   * Creators' accounts are read with their recent posts. A brand account is read for its
   * profile and follower count only, so the progress skips the posts step.
   */
  readsPosts?: boolean;
  /** "We read …" / "We never …" under the handle field. */
  access: { read: string; never: string };
};

// Connect one platform: ask for the handle, then show each stage while we read the account.
// The dialog has its own URL (…/accounts/connect/{platform}, for creators and brands);
// Instagram and YouTube send the user back to it after sign-in, and the dialog picks up from
// there. The page mounts a fresh dialog (keyed) for every connect, so it starts at the handle.
export function ConnectDialog<TProfile>({
  platform,
  mode,
  open,
  onOpenChange,
  profileKind,
  profileId,
  save,
  onConnected,
  defaultHandle = "",
  oauthReturn = null,
  readsPosts = true,
  access,
}: ConnectDialogProps<TProfile>) {
  const name = platformName(platform);
  const isLookup = mode === ConnectionMode.PublicLookup;
  // Instagram confirms the handle at sign-in; YouTube and Bluesky need it to find the account.
  const handleRequired = isLookup || platform !== Platform.Instagram;
  const formRef = useRef<HTMLFormElement>(null);

  const { state, start, resume, reset, openTab, reopenTab } = useSocialConnect({
    platform,
    profileKind,
    profileId,
    save,
    onSaved: onConnected,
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
                ? trans("social.dialog.progressTitle", { platform: name })
                : isLookup
                  ? trans("social.dialog.lookupTitle", { platform: name })
                  : trans("social.dialog.title", { platform: name })}
            </DialogTitle>
            <DialogDescription>
              {busy
                ? readsPosts
                  ? trans("social.dialog.progressDescription")
                  : trans("social.dialog.progressDescriptionProfile")
                : isLookup
                  ? trans("social.dialog.lookupDescription", { platform: name })
                  : trans("social.dialog.description", { platform: name })}
            </DialogDescription>
          </div>
        </DialogHeader>

        {/* With mocks on, nothing reaches the platform: say so instead of faking a sign-in. */}
        {env.mockSocial && !busy ? (
          <Alert className={styles.demo}>
            <FlaskConical aria-hidden />
            <AlertTitle>{trans("social.dialog.demoTitle")}</AlertTitle>
            <AlertDescription>{trans("social.dialog.demoBody", { platform: name })}</AlertDescription>
          </Alert>
        ) : null}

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
                    {trans("social.dialog.handle", { platform: name })}
                    {handleRequired ? <RequiredMark /> : null}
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
                      placeholder={trans("social.dialog.handlePlaceholder")}
                      aria-invalid={fieldState.invalid || undefined}
                      aria-describedby={`${handleId}-hint ${handleId}-error`}
                    />
                  </InputGroup>
                  {!isLookup ? (
                    <FieldDescription id={`${handleId}-hint`}>
                      {trans("social.dialog.handleHint")}
                    </FieldDescription>
                  ) : null}
                  <FormError id={`${handleId}-error`} message={handleError} />
                </Field>
              )}
            />
            <div className={styles.access}>
              <p className={styles.accessLine}>
                <ShieldCheck
                  className={mergeClassProp(styles.accessIcon, styles.accessIconRead)}
                  aria-hidden
                />
                <span>
                  <span className={styles.accessLabel}>
                    {trans("social.access.readLabel")}:{" "}
                  </span>
                  {access.read}
                </span>
              </p>
              <p className={styles.accessLine}>
                <CircleX className={styles.accessIcon} aria-hidden />
                <span>
                  <span className={styles.accessLabel}>
                    {trans("social.access.neverLabel")}:{" "}
                  </span>
                  {access.never}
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
            readsPosts={readsPosts}
            onReopen={reopenTab}
          />
        ) : null}

        {state.phase === ConnectPhase.HandedBack ? (
          <div className={styles.outcome} role="status">
            <CircleCheck className={styles.outcomeIcon} aria-hidden />
            <p className={styles.outcomeTitle}>
              {trans("social.dialog.handedBackTitle", { platform: name })}
            </p>
            <p className={common.mutedText}>{trans("social.dialog.handedBackDescription")}</p>
          </div>
        ) : null}

        {state.phase === ConnectPhase.Done ? (
          <div className={styles.outcome}>
            <CircleCheck className={styles.outcomeIcon} aria-hidden />
            <p className={styles.outcomeTitle}>
              {trans("social.dialog.doneTitle", { platform: name })}
            </p>
            <p className={common.mutedText}>
              {readsPosts
                ? trans("social.dialog.doneDescription", {
                    handle: state.preview?.handle ?? "",
                    audience: audienceText(platform, state.preview?.followers ?? null),
                    count: state.postsRead,
                  })
                : trans("social.dialog.doneDescriptionProfile", {
                    handle: state.preview?.handle ?? "",
                    audience: audienceText(platform, state.preview?.followers ?? null),
                  })}
            </p>
          </div>
        ) : null}

        {state.phase === ConnectPhase.Failed || state.phase === ConnectPhase.Cancelled ? (
          <Alert variant="destructive">
            <CircleAlert aria-hidden />
            <AlertTitle>
              {state.phase === ConnectPhase.Failed
                ? trans("social.dialog.failedTitle", { platform: name })
                : trans("social.dialog.cancelledTitle")}
            </AlertTitle>
            <AlertDescription>
              {state.phase === ConnectPhase.Failed
                ? state.error
                : (state.error ??
                  trans("social.dialog.cancelledDescription", { platform: name }))}
            </AlertDescription>
          </Alert>
        ) : null}

        <DialogFooter>
          {state.phase === ConnectPhase.Idle ? (
            <>
              <Button type="button" variant="outline" onClick={close}>
                {trans("social.dialog.cancel")}
              </Button>
              <Button type="submit" form={`${handleId}-form`} onClick={onSubmitClick}>
                {isLookup
                  ? trans("social.dialog.continueLookup")
                  : trans("social.dialog.continueOAuth", { platform: name })}
              </Button>
            </>
          ) : null}
          {busy ? (
            <Button type="button" variant="outline" onClick={close}>
              {trans("social.dialog.cancel")}
            </Button>
          ) : null}
          {state.phase === ConnectPhase.HandedBack ? (
            <Button type="button" onClick={() => window.close()}>
              {trans("social.dialog.closeTab")}
            </Button>
          ) : null}
          {state.phase === ConnectPhase.Done ? (
            <Button type="button" onClick={close}>
              {trans("social.dialog.done")}
            </Button>
          ) : null}
          {state.phase === ConnectPhase.Failed || state.phase === ConnectPhase.Cancelled ? (
            <>
              <Button type="button" variant="outline" onClick={close}>
                {trans("social.dialog.cancel")}
              </Button>
              <Button type="button" onClick={reset}>
                {trans("social.dialog.tryAgain")}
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
  readsPosts,
  onReopen,
}: {
  state: ConnectState;
  platform: Platform;
  mode: ConnectionMode;
  readsPosts: boolean;
  onReopen: () => void;
}) {
  const name = platformName(platform);
  const percent = connectPercent(state);
  const current =
    state.phase === ConnectPhase.Saving
      ? 3
      : STAGE_ORDER.indexOf(state.stage ?? ConnectionStage.Authorizing);
  const posts = { read: state.postsRead, total: state.postsTotal };
  const found = state.preview?.handle ? `@${state.preview.handle}` : name;

  const profileDone =
    mode === ConnectionMode.OAuth
      ? readsPosts
        ? trans("social.dialog.stages.profileDone")
        : trans("social.dialog.stages.profileOnlyDone")
      : trans("social.dialog.stages.foundAccount", { account: found });

  const rows = [
    ...(mode === ConnectionMode.OAuth
      ? [
          {
            index: 0,
            active: trans("social.dialog.stages.authorizing", { platform: name }),
            done: trans("social.dialog.stages.authorized"),
          },
        ]
      : []),
    {
      index: 1,
      active: readsPosts
        ? trans("social.dialog.stages.profile")
        : trans("social.dialog.stages.profileOnly"),
      done: profileDone,
    },
    ...(readsPosts
      ? [
          {
            index: 2,
            active: posts.total
              ? trans("social.dialog.stages.posts", posts)
              : trans("social.dialog.stages.postsStarting"),
            done: trans("social.dialog.stages.postsDone", {
              read: posts.read,
              total: posts.total,
            }),
          },
        ]
      : []),
    {
      index: 3,
      active: readsPosts
        ? trans("social.dialog.stages.saving")
        : trans("social.dialog.stages.savingProfile"),
      done: trans("social.dialog.stages.saved"),
    },
  ];

  return (
    <div className={common.stackMedium} aria-live="polite">
      <div className={styles.progress}>
        <div className={styles.progressLabels}>
          <span>{name}</span>
          <span className={styles.progressPercent}>{percent}%</span>
        </div>
        <Progress
          value={percent}
          aria-label={trans("social.dialog.progressLabel")}
          className={common.successBar}
        />
        {state.message && state.phase === ConnectPhase.Connecting ? (
          <p className={common.hint}>{state.message}</p>
        ) : null}
      </div>
      <ol className={common.stack}>
        {rows.map((row) => {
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
                  {trans("social.dialog.redirectHint", { platform: name })}
                </p>
              ) : null}
              {row.index === 0 && status === "active" && state.signInUrl ? (
                <p className={styles.stageNote}>
                  {trans("social.dialog.tabHint", { platform: name })}{" "}
                  <Button
                    type="button"
                    variant="link"
                    size="sm"
                    className={styles.stageNoteLink}
                    onClick={onReopen}
                  >
                    {trans("social.dialog.reopenTab")}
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
