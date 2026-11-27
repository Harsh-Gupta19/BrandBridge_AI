import { Globe, Info, Megaphone, Users } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { useApi } from "@/hooks/useApi";
import { Trans, trans } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import { CampaignStatus } from "@/services/Campaigns/types";
import { wallService } from "@/services/Wall/wallService";
import type { Audience, PostKind, WallAuthor, WallPost } from "@/services/Wall/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { initials } from "../campaigns/discovery/format";
import styles from "./WallComposer.module.scss";
import { guidelineFlags, KIND_ICON, MAX_POST_LENGTH } from "./wallFormat";

const NONE = "none";
const CREATOR_KINDS: PostKind[] = ["IDEA", "RESULT", "QUESTION", "TIP"];
const BRAND_KINDS: PostKind[] = ["OPEN_CALL", "IDEA", "RESULT", "QUESTION", "TIP"];

interface Props {
  me: WallAuthor;
  onCreated: (post: WallPost) => void;
  /** Open the full composer (F03), carrying over what was typed. */
  onOpenDialog: (kind: PostKind, body: string) => void;
}

// The quick composer at the top of the Wall. A creator (F01) types and posts an idea, a
// question or a tip. A brand (F04) starts on "Open call", which needs one of its live campaigns
// before Post is enabled. A result needs a collaboration, so its chip opens the full composer.
export function WallComposer({ me, onCreated, onOpenDialog }: Props) {
  const isBrand = me.role === "BRAND";
  const [kind, setKind] = useState<PostKind>(isBrand ? "OPEN_CALL" : "IDEA");
  const [body, setBody] = useState("");
  const [audience, setAudience] = useState<Audience>("EVERYONE");
  const [campaignId, setCampaignId] = useState(NONE);

  const campaigns = useApi((signal) => campaignService.listMine(signal, CampaignStatus.Published), {
    immediate: isBrand,
  });
  const send = useApi(
    (signal) =>
      wallService.post(signal, {
        kind,
        body: body.trim(),
        topics: [],
        audience,
        linked_campaign_id: kind === "OPEN_CALL" && campaignId !== NONE ? campaignId : null,
      }),
    {
      onSuccess: (post) => {
        onCreated(post);
        setBody("");
        setCampaignId(NONE);
      },
    },
  );

  const live = campaigns.data ?? [];
  const isOpenCall = kind === "OPEN_CALL";
  const flags = guidelineFlags(body);
  const tooLong = body.length > MAX_POST_LENGTH;
  const ready =
    body.trim().length > 0 && !tooLong && !flags.length && (!isOpenCall || campaignId !== NONE);

  const pick = (k: PostKind) => {
    if (k === "RESULT") onOpenDialog(k, body);
    else setKind(k);
  };

  const chips = (
    <span className={common.rowWrap} role="radiogroup" aria-label={trans("wall.new.kind")}>
      {(isBrand ? BRAND_KINDS : CREATOR_KINDS).map((k) => {
        const Icon = KIND_ICON[k];
        return (
          <button
            key={k}
            type="button"
            role="radio"
            aria-checked={kind === k}
            className={mergeClassProp(styles.kindChip, kind === k && styles.kindChipOn)}
            onClick={() => pick(k)}
          >
            <Icon aria-hidden />
            {trans(`wall.kinds.${k}`)}
          </button>
        );
      })}
    </span>
  );

  const audienceSelect = (
    <Select value={audience} onValueChange={(value) => setAudience(value as Audience)}>
      <SelectTrigger
        aria-label={trans("wall.new.whoSees")}
        className={isBrand ? styles.fieldSelect : styles.audienceSelect}
      >
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {(["EVERYONE", "FOLLOWERS"] as const).map((a) => (
          <SelectItem key={a} value={a}>
            {a === "EVERYONE" ? <Globe aria-hidden /> : <Users aria-hidden />}
            {trans(`wall.audience.${a}`)}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );

  const input = (
    <Input
      value={body}
      onChange={(event) => setBody(event.target.value)}
      placeholder={trans(
        isBrand && isOpenCall
          ? "wall.composerBrand"
          : isBrand
            ? `wall.placeholders.${kind}`
            : "wall.composer",
      )}
      aria-label={trans(`wall.new.bodyLabel.${kind}`)}
      aria-invalid={tooLong || flags.length > 0}
    />
  );

  const postButton = (
    <Button type="submit" disabled={!ready || send.isLoading}>
      {send.isLoading ? <Spinner data-icon="inline-start" /> : null}
      {isOpenCall ? trans("wall.postOpenCall") : trans("wall.post")}
    </Button>
  );

  return (
    <Card className={common.cardCompact}>
      <CardContent>
        <form
          className={styles.composer}
          onSubmit={(event) => {
            event.preventDefault();
            if (ready) void send.execute();
          }}
        >
          <span
            className={mergeClassProp(styles.avatar, isBrand && styles.avatarBrand)}
            aria-hidden
          >
            {initials(me.name)}
          </span>
          {isBrand ? (
            <div className={common.stack}>
              {chips}
              <div className={styles.fields}>
                {isOpenCall ? (
                  <label className={common.stackSmall}>
                    <span className={styles.label}>{trans("wall.new.linkCampaign")}</span>
                    <Select value={campaignId} onValueChange={setCampaignId}>
                      <SelectTrigger
                        aria-label={trans("wall.new.linkCampaign")}
                        className={styles.fieldSelect}
                      >
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value={NONE}>
                          <Megaphone aria-hidden />
                          {trans("wall.new.chooseCampaign")}
                        </SelectItem>
                        {live.map((c) => (
                          <SelectItem key={c.id} value={c.id}>
                            {c.title}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                    <span className={common.hint}>
                      {campaigns.data && !live.length ? (
                        <Trans
                          k="wall.noLiveCampaign"
                          values={{
                            link: (text) => (
                              <Link to={paths.dashboard.newCampaign.root} className={common.link}>
                                {text}
                              </Link>
                            ),
                          }}
                        />
                      ) : (
                        trans("wall.new.openCallNote")
                      )}
                    </span>
                  </label>
                ) : null}
                <label className={common.stackSmall}>
                  <span className={styles.label}>{trans("wall.new.whoSees")}</span>
                  {audienceSelect}
                  <span className={common.hint}>{trans("wall.followersOnlyNote")}</span>
                </label>
              </div>
              {input}
              <div className={styles.submitRow}>
                <span className={mergeClassProp(common.hint, common.row)}>
                  {isOpenCall && campaignId === NONE ? (
                    <>
                      <Info className={common.iconSmall} aria-hidden />
                      {trans("wall.postDisabledNote")}
                    </>
                  ) : null}
                </span>
                {postButton}
              </div>
            </div>
          ) : (
            <div className={common.stackSmall}>
              <div className={styles.inputRow}>
                {input}
                {postButton}
              </div>
              <div className={styles.submitRow}>
                {chips}
                {audienceSelect}
              </div>
            </div>
          )}
        </form>
        {tooLong || flags.length || send.error ? (
          <Alert variant="destructive" className={styles.alert}>
            <AlertDescription>
              {send.error
                ? send.error.message
                : tooLong
                  ? trans("wall.new.tooLong", { max: MAX_POST_LENGTH })
                  : trans(`wall.new.flag.${flags[0]}`)}
            </AlertDescription>
          </Alert>
        ) : null}
      </CardContent>
    </Card>
  );
}
