import {
  Bell,
  FilePen,
  Globe,
  LayoutList,
  Lock,
  Scale,
  Send,
  ShieldCheck,
  Users,
  X,
} from "lucide-react";
import { useState } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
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
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import { CampaignStatus } from "@/services/Campaigns/types";
import { proposalService } from "@/services/Proposals/proposalService";
import { wallService } from "@/services/Wall/wallService";
import type { Audience, PostKind, WallAuthor, WallPost } from "@/services/Wall/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./NewPostDialog.module.scss";
import { guidelineFlags, KIND_ICON, MAX_POST_LENGTH, POST_KINDS } from "./wallFormat";

const MAX_TAGS = 5;
/** What the API stores at most; a draft may run over the posting limit up to this. */
const MAX_STORED = 2000;
const NONE = "none";

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  me: WallAuthor;
  initialKind: PostKind;
  /** Text already typed in the quick composer. */
  initialBody?: string;
  /** One of my drafts to continue (F05 · Continue editing). */
  draft?: WallPost;
  /** The post that was published, or the draft that was saved. */
  onCreated: (post: WallPost) => void;
}

// F03 · New post: the kind, who can see it, the campaign it is about (an open call must link
// one of the brand's live campaigns; a creator's result links a collaboration), the text and
// the tags. It can be posted, or saved as a draft only its author sees. Fees are never shown.
export function NewPostDialog({
  open,
  onOpenChange,
  me,
  initialKind,
  initialBody = "",
  draft,
  onCreated,
}: Props) {
  const isBrand = me.role === "BRAND";
  const startBody = draft?.body ?? initialBody;
  const [kind, setKind] = useState<PostKind>(draft?.kind ?? initialKind);
  const [audience, setAudience] = useState<Audience>(draft?.audience ?? "EVERYONE");
  const [campaignId, setCampaignId] = useState<string>(draft?.linked_campaign?.id ?? NONE);
  const [body, setBody] = useState(startBody);
  const [tags, setTags] = useState<string[]>(draft?.topics ?? []);
  const [tag, setTag] = useState("");
  const [confirmDiscard, setConfirmDiscard] = useState(false);

  // Brands link their live campaigns; creators link a campaign they collaborated on.
  const campaigns = useApi<{ id: string; title: string }[], []>(
    async (signal) => {
      if (isBrand) {
        const rows = await campaignService.listMine(signal, CampaignStatus.Published);
        return { ...rows, data: rows.data.map((c) => ({ id: c.id, title: c.title })) };
      }
      const board = await proposalService.board(signal);
      const seen = new Map<string, string>();
      for (const c of Object.values(board.data.columns).flat())
        if (c.my_side === "CREATOR" && c.status !== "CANCELLED")
          seen.set(c.campaign.id, c.campaign.title);
      return { ...board, data: [...seen].map(([id, title]) => ({ id, title })) };
    },
    { immediate: true },
  );
  const send = useApi<WallPost, [boolean]>(
    (signal, publish) => {
      const fields = {
        kind,
        body: body.trim(),
        topics: tags,
        audience,
        linked_campaign_id: campaignId === NONE ? null : campaignId,
      };
      return draft
        ? wallService.update(signal, draft.id, { ...fields, publish })
        : wallService.post(signal, { ...fields, draft: !publish });
    },
    {
      onSuccess: (post) => {
        onCreated(post);
        onOpenChange(false);
      },
    },
  );

  const options = campaigns.data ?? [];
  const needsCampaign = kind === "OPEN_CALL" || (kind === "RESULT" && !isBrand);
  // A creator's result is about work done here: without a collaboration there is nothing to post.
  const noCollaborations = !isBrand && campaigns.data !== undefined && !options.length;
  const disabledKind = (k: PostKind) =>
    (k === "OPEN_CALL" && !isBrand) || (k === "RESULT" && noCollaborations);
  const addTag = () => {
    const t = tag.trim().replace(/^#/, "").toLowerCase();
    if (t && !tags.includes(t) && tags.length < MAX_TAGS) setTags([...tags, t]);
    setTag("");
  };
  const flags = guidelineFlags(body);
  const tooLong = body.length > MAX_POST_LENGTH;
  const hasText = body.trim().length > 0;
  const ready = hasText && !tooLong && !flags.length && (!needsCampaign || campaignId !== NONE);
  const canSaveDraft = hasText && body.length <= MAX_STORED;
  const dirty = body !== startBody || tags.join() !== (draft?.topics ?? []).join();

  // Closing with unsaved text asks first.
  const requestClose = (next: boolean) => {
    if (next) return;
    if (dirty && !send.isLoading) setConfirmDiscard(true);
    else onOpenChange(false);
  };

  return (
    <Dialog open={open} onOpenChange={requestClose}>
      <DialogContent className={styles.dialog}>
        <DialogHeader>
          <DialogTitle>{trans(draft ? "wall.new.titleDraft" : "wall.new.title")}</DialogTitle>
          <DialogDescription>{trans(`wall.new.lead.${kind}`)}</DialogDescription>
        </DialogHeader>

        <div className={styles.columns}>
          <div className={styles.form}>
            <div className={common.stackSmall}>
              <span className={styles.label}>{trans("wall.new.kind")}</span>
              <div className={styles.kinds} role="radiogroup" aria-label={trans("wall.new.kind")}>
                {POST_KINDS.map((k) => {
                  const Icon = KIND_ICON[k];
                  return (
                    <button
                      key={k}
                      type="button"
                      role="radio"
                      aria-checked={kind === k}
                      disabled={disabledKind(k)}
                      className={mergeClassProp(styles.kind, kind === k && styles.kindOn)}
                      onClick={() => setKind(k)}
                    >
                      <Icon aria-hidden />
                      {trans(`wall.kinds.${k}`)}
                    </button>
                  );
                })}
              </div>
              <span className={common.hint}>
                {trans(noCollaborations ? "wall.new.noCollaborations" : "wall.new.kindNote")}
              </span>
            </div>

            {kind === "OPEN_CALL" || kind === "RESULT" ? (
              <div className={common.stackSmall}>
                <span className={styles.label}>
                  {trans(kind === "OPEN_CALL" ? "wall.new.linkCampaign" : "wall.new.whichCollab")}
                </span>
                <Select value={campaignId} onValueChange={setCampaignId}>
                  <SelectTrigger
                    aria-label={trans(
                      kind === "OPEN_CALL" ? "wall.new.linkCampaign" : "wall.new.whichCollab",
                    )}
                    className={styles.select}
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value={NONE}>
                      {trans(
                        kind === "OPEN_CALL"
                          ? "wall.new.chooseCampaign"
                          : needsCampaign
                            ? "wall.new.chooseCollab"
                            : "wall.new.noCampaign",
                      )}
                    </SelectItem>
                    {options.map((c) => (
                      <SelectItem key={c.id} value={c.id}>
                        {c.title}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <span className={common.hint}>
                  {options.length || !isBrand
                    ? trans(kind === "OPEN_CALL" ? "wall.new.openCallNote" : "wall.new.resultNote")
                    : trans("wall.new.noLiveCampaign")}
                </span>
              </div>
            ) : null}

            {kind === "RESULT" ? (
              <div className={styles.numbers}>
                <div className={styles.numbersHead}>
                  <span className={common.eyebrow}>{trans("wall.new.numbers.title")}</span>
                </div>
                <p className={mergeClassProp(common.hint, styles.numbersRow)}>
                  {trans("wall.new.numbers.notYet")}
                </p>
                <p className={styles.numbersRow}>
                  <span className={common.row}>
                    <Lock className={common.iconSmall} aria-hidden />
                    {trans("wall.new.numbers.fee")}
                  </span>
                  <span className={common.mutedText}>{trans("wall.new.numbers.never")}</span>
                  <Badge variant="secondary">
                    <Lock data-icon="inline-start" />
                    {trans("wall.new.numbers.private")}
                  </Badge>
                </p>
              </div>
            ) : null}

            <label className={common.stackSmall}>
              <span className={styles.label}>{trans(`wall.new.bodyLabel.${kind}`)}</span>
              <Textarea
                value={body}
                onChange={(e) => setBody(e.target.value.slice(0, MAX_STORED))}
                rows={5}
                placeholder={trans(`wall.placeholders.${kind}`)}
                aria-invalid={tooLong || flags.length > 0}
              />
              <span
                className={mergeClassProp(common.hint, styles.right, tooLong && styles.overLimit)}
              >
                {trans("wall.new.count", {
                  n: body.length.toLocaleString(),
                  max: MAX_POST_LENGTH.toLocaleString(),
                })}
              </span>
            </label>

            <div className={common.stackSmall}>
              <span className={common.rowBetween}>
                <span className={styles.label}>{trans("wall.new.tags")}</span>
                <span className={common.hint}>
                  {trans("wall.new.tagCount", { n: tags.length, max: MAX_TAGS })}
                </span>
              </span>
              <div className={styles.tags}>
                {tags.map((t) => (
                  <Badge key={t} variant="outline">
                    {t}
                    <button
                      type="button"
                      className={styles.tagRemove}
                      aria-label={trans("wall.new.removeTag", { tag: t })}
                      onClick={() => setTags(tags.filter((x) => x !== t))}
                    >
                      <X aria-hidden />
                    </button>
                  </Badge>
                ))}
                <Input
                  value={tag}
                  onChange={(e) => setTag(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === ",") {
                      e.preventDefault();
                      addTag();
                    }
                  }}
                  onBlur={addTag}
                  disabled={tags.length >= MAX_TAGS}
                  placeholder={trans("wall.new.addTag")}
                  aria-label={trans("wall.new.addTag")}
                  className={styles.tagInput}
                />
              </div>
            </div>
          </div>

          <aside className={styles.form}>
            <div className={common.stackSmall}>
              <span className={styles.label}>{trans("wall.new.whoSees")}</span>
              <div
                className={styles.audiences}
                role="radiogroup"
                aria-label={trans("wall.new.whoSees")}
              >
                {(["EVERYONE", "FOLLOWERS"] as const).map((a) => (
                  <button
                    key={a}
                    type="button"
                    role="radio"
                    aria-checked={audience === a}
                    className={mergeClassProp(styles.audience, audience === a && styles.audienceOn)}
                    onClick={() => setAudience(a)}
                  >
                    {a === "EVERYONE" ? <Globe aria-hidden /> : <Users aria-hidden />}
                    <span className={common.textColumn}>
                      <strong>{trans(`wall.audience.${a}`)}</strong>
                      <span className={common.hint}>{trans(`wall.new.audienceNote.${a}`)}</span>
                    </span>
                  </button>
                ))}
              </div>
            </div>
            <div className={styles.whenBox}>
              <span className={common.eyebrow}>{trans("wall.new.whenTitle")}</span>
              <p className={styles.whenRow}>
                <LayoutList className={common.iconSmall} aria-hidden />
                {trans("wall.new.when.appears", { kind: trans(`wall.tabs.${tabOf(kind)}`) })}
              </p>
              <p className={styles.whenRow}>
                <Bell className={common.iconSmall} aria-hidden />
                {trans("wall.new.when.followers")}
              </p>
              <p className={styles.whenRow}>
                <Scale className={common.iconSmall} aria-hidden />
                {trans("wall.new.when.match")}
              </p>
              <p className={styles.whenRow}>
                <FilePen className={common.iconSmall} aria-hidden />
                {trans("wall.new.when.fixed")}
              </p>
            </div>
            <p className={mergeClassProp(common.hint, styles.whenRow)}>
              <ShieldCheck className={common.iconSmall} aria-hidden />
              {trans("wall.new.guidelines")}
            </p>
          </aside>
        </div>

        {tooLong || flags.length || send.error ? (
          <Alert variant="destructive">
            <AlertDescription>
              {send.error
                ? send.error.message
                : tooLong
                  ? trans("wall.new.tooLong", { max: MAX_POST_LENGTH.toLocaleString() })
                  : trans(`wall.new.flag.${flags[0]}`)}
            </AlertDescription>
          </Alert>
        ) : null}
        <DialogFooter className={styles.footer}>
          <Button
            type="button"
            variant="ghost"
            disabled={!canSaveDraft || send.isLoading}
            onClick={() => void send.execute(false)}
          >
            <FilePen data-icon="inline-start" />
            {trans("wall.new.saveDraft")}
          </Button>
          <span className={common.rowWrap}>
            <span className={common.hint}>
              {trans("wall.new.postingAs", {
                name: me.name,
                audience: trans(`wall.audience.${audience}`),
              })}
            </span>
            <Button type="button" variant="outline" onClick={() => requestClose(false)}>
              {trans("wall.new.cancel")}
            </Button>
            <Button
              type="button"
              disabled={!ready || send.isLoading}
              onClick={() => void send.execute(true)}
            >
              {send.isLoading ? (
                <Spinner data-icon="inline-start" />
              ) : (
                <Send data-icon="inline-start" />
              )}
              {trans("wall.new.post", { kind: trans(`wall.kinds.${kind}`).toLowerCase() })}
            </Button>
          </span>
        </DialogFooter>

        <AlertDialog open={confirmDiscard} onOpenChange={setConfirmDiscard}>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>{trans("wall.new.discard.title")}</AlertDialogTitle>
              <AlertDialogDescription>{trans("wall.new.discard.body")}</AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>{trans("wall.new.discard.keep")}</AlertDialogCancel>
              <AlertDialogAction variant="destructive" onClick={() => onOpenChange(false)}>
                {trans("wall.new.discard.confirm")}
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </DialogContent>
    </Dialog>
  );
}

// The feed tab a kind is listed under (questions and tips are only in All).
function tabOf(kind: PostKind): "ALL" | "OPEN_CALL" | "RESULT" | "IDEA" {
  return kind === "OPEN_CALL" || kind === "RESULT" || kind === "IDEA" ? kind : "ALL";
}
