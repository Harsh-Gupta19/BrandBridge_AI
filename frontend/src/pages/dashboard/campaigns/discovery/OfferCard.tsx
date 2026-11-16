import { Send } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { proposalService } from "@/services/Proposals/proposalService";
import common from "@/common.module.scss";

import styles from "./OfferCard.module.scss";

interface Props {
  /** invite: the brand invites this creator (E02). pitch: the creator pitches the campaign (B12). */
  mode: "invite" | "pitch";
  campaignId: string;
  creatorId?: string;
  matchScoreId?: string | null;
}

// The first offer, from either side. Stores match_score_id so conversions can be studied later.
export function OfferCard({ mode, campaignId, creatorId, matchScoreId }: Props) {
  const [message, setMessage] = useState("");
  const [amount, setAmount] = useState("");
  const send = useApi((signal) => {
    const body = {
      message: message.trim() || null,
      amount: amount ? Number(amount) : null,
      match_score_id: matchScoreId ?? null,
    };
    return mode === "invite"
      ? proposalService.invite(signal, campaignId, { ...body, creator_id: creatorId ?? "" })
      : proposalService.pitch(signal, campaignId, body);
  });
  const k = (key: string) => trans(`offer.${mode}.${key}` as never);

  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <CardTitle className={common.cardTitle}>{k("title")}</CardTitle>
        <CardDescription>{k("body")}</CardDescription>
      </CardHeader>
      <CardContent>
        {send.data ? (
          <p className={styles.done}>
            <Badge className={common.badgeSuccess}>{k("sent")}</Badge>
            <Link to={paths.dashboard.proposalDetail(send.data.id)} className={common.link}>
              {trans("offer.open")}
            </Link>
          </p>
        ) : (
          <form
            className={styles.form}
            onSubmit={(event) => {
              event.preventDefault();
              void send.execute();
            }}
          >
            <label className={styles.field}>
              <span className={common.eyebrow}>{trans("offer.message")}</span>
              <Textarea
                value={message}
                onChange={(event) => setMessage(event.target.value)}
                placeholder={k("placeholder")}
                maxLength={2000}
                rows={3}
              />
            </label>
            <label className={styles.field}>
              <span className={common.eyebrow}>{trans("offer.amount")}</span>
              <Input
                className={styles.amount}
                type="number"
                min={0}
                step={100}
                value={amount}
                onChange={(event) => setAmount(event.target.value)}
                placeholder={trans("offer.amountPlaceholder")}
              />
            </label>
            <div className={common.rowWrap}>
              <Button type="submit" disabled={send.isLoading}>
                {send.isLoading ? (
                  <Spinner data-icon="inline-start" />
                ) : (
                  <Send data-icon="inline-start" />
                )}
                {k("send")}
              </Button>
              {send.error ? <p className={common.hint}>{send.error.message}</p> : null}
            </div>
          </form>
        )}
      </CardContent>
    </Card>
  );
}
