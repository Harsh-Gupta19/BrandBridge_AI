import { Bell, Globe, LayoutList, Scale, Send, ShieldCheck, Users, X } from "lucide-react";
import { useState } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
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
import { KIND_ICON } from "./wallFormat";

const KINDS: PostKind[] = ["IDEA", "OPEN_CALL", "RESULT", "QUESTION"];
const MAX_BODY = 2000;
const MAX_TAGS = 5;
const NONE = "none";

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  me: WallAuthor;
  initialKind: PostKind;
  onCreated: (post: WallPost) => void;
}

// F03 · New post: the kind, who can see it, the campaign it is about (an open call must link
// one of the brand's live campaigns; a result links a collaboration), the text and the tags.
export function NewPostDialog({ open, onOpenChange, me, initialKind, onCreated }: Props) {
  const isBrand = me.role === "BRAND";
  const [kind, setKind] = useState<PostKind>(initialKind);
  const [audience, setAudience] = useState<Audience>("EVERYONE");
  const [campaignId, setCampaignId] = useState<string>(NONE);
  const [body, setBody] = useState("");
  const [tags, setTags] = useState<string[]>([]);
  const [tag, setTag] = useState("");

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
  const send = useApi(
    (signal) =>
      wallService.post(signal, {
        kind,
        body: body.trim(),
        topics: tags,
        audience,
        linked_campaign_id: campaignId === NONE ? null : campaignId,
      }),
    {
      onSuccess: (post) => {
        onCreated(post);
        setBody("");
        setTags([]);
        setCampaignId(NONE);
        onOpenChange(false);
      },
    },
  );

  const options = campaigns.data ?? [];
  const needsCampaign = kind === "OPEN_CALL";
  const disabledKind = (k: PostKind) => k === "OPEN_CALL" && !isBrand;
  const addTag = () => {
    const t = tag.trim().replace(/^#/, "").toLowerCase();
    if (t && !tags.includes(t) && tags.length < MAX_TAGS) setTags([...tags, t]);
    setTag("");
  };
  const ready = body.trim().length > 0 && (!needsCampaign || campaignId !== NONE);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className={styles.dialog}>
        <DialogHeader>
          <DialogTitle>{trans("wall.new.title")}</DialogTitle>
          <DialogDescription>{trans(`wall.new.lead.${kind}`)}</DialogDescription>
        </DialogHeader>

        <div className={styles.columns}>
          <div className={common.stack}>
            <div className={common.stackSmall}>
              <span className={styles.label}>{trans("wall.new.kind")}</span>
              <div className={styles.kinds} role="radiogroup" aria-label={trans("wall.new.kind")}>
                {KINDS.map((k) => {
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
              <span className={common.hint}>{trans("wall.new.kindNote")}</span>
            </div>

            {kind === "OPEN_CALL" || kind === "RESULT" ? (
              <div className={common.stackSmall}>
                <span className={styles.label}>
                  {trans(kind === "OPEN_CALL" ? "wall.new.linkCampaign" : "wall.new.whichCollab")}
                </span>
                <Select value={campaignId} onValueChange={setCampaignId}>
                  <SelectTrigger aria-label={trans("wall.new.linkCampaign")}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value={NONE}>
                      {trans(needsCampaign ? "wall.new.chooseCampaign" : "wall.new.noCampaign")}
                    </SelectItem>
                    {options.map((c) => (
                      <SelectItem key={c.id} value={c.id}>
                        {c.title}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <span className={common.hint}>
                  {options.length
                    ? trans(needsCampaign ? "wall.new.openCallNote" : "wall.new.resultNote")
                    : trans(isBrand ? "wall.new.noLiveCampaign" : "wall.new.noCollaborations")}
                </span>
              </div>
            ) : null}

            <label className={common.stackSmall}>
              <span className={styles.label}>{trans(`wall.new.bodyLabel.${kind}`)}</span>
              <Textarea
                value={body}
                onChange={(e) => setBody(e.target.value.slice(0, MAX_BODY))}
                rows={5}
                placeholder={trans(`wall.placeholders.${kind}`)}
              />
              <span className={mergeClassProp(common.hint, styles.right)}>
                {body.length} / {MAX_BODY}
              </span>
            </label>

            <div className={common.stackSmall}>
              <span className={common.rowBetween}>
                <span className={styles.label}>{trans("wall.new.tags")}</span>
                <span className={common.hint}>
                  {tags.length} / {MAX_TAGS}
                </span>
              </span>
              <div className={styles.tags}>
                {tags.map((t) => (
                  <Badge key={t} variant="secondary">
                    #{t}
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

          <aside className={common.stack}>
            <div className={common.stackSmall}>
              <span className={styles.label}>{trans("wall.new.whoSees")}</span>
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
            <div className={styles.whenBox}>
              <span className={common.eyebrow}>{trans("wall.new.whenTitle")}</span>
              <p className={common.row}>
                <LayoutList className={common.iconSmall} aria-hidden />
                {trans("wall.new.when.appears", { kind: trans(`wall.kinds.${kind}`) })}
              </p>
              <p className={common.row}>
                <Bell className={common.iconSmall} aria-hidden />
                {trans("wall.new.when.followers")}
              </p>
              <p className={common.row}>
                <Scale className={common.iconSmall} aria-hidden />
                {trans("wall.new.when.match")}
              </p>
            </div>
            <p className={mergeClassProp(common.hint, common.row)}>
              <ShieldCheck className={common.iconSmall} aria-hidden />
              {trans("wall.new.guidelines")}
            </p>
          </aside>
        </div>

        {send.error ? (
          <Alert variant="destructive">
            <AlertDescription>{send.error.message}</AlertDescription>
          </Alert>
        ) : null}
        <DialogFooter className={styles.footer}>
          <span className={common.hint}>
            {trans("wall.new.postingAs", {
              name: me.name,
              audience: trans(`wall.audience.${audience}`),
            })}
          </span>
          <span className={common.rowWrap}>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              {trans("wall.new.cancel")}
            </Button>
            <Button
              type="button"
              disabled={!ready || send.isLoading}
              onClick={() => void send.execute()}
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
      </DialogContent>
    </Dialog>
  );
}
