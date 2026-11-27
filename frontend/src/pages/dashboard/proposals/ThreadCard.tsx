import { Send } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { trans } from "@/i18n";
import type { Side, ThreadMessage } from "@/services/Proposals/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { initials } from "../campaigns/discovery/format";
import styles from "./ThreadCard.module.scss";

interface Props {
  messages: ThreadMessage[];
  mySide: Side;
  /** The other side's name, shown on their messages and in the reply box. */
  otherName?: string;
  sending: boolean;
  onSend: (body: string) => Promise<unknown>;
  inputId?: string;
  /** Text the reply box starts with ("Change a deadline", "Raise an issue"). */
  initialBody?: string;
  /** C07 names the card "Thread" and says it continues from the proposal. */
  title?: string;
  description?: string;
  placeholder?: string;
}

function when(iso: string | null) {
  return iso
    ? new Date(iso).toLocaleString(undefined, {
        day: "numeric",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "";
}

// The message thread under a proposal or a collaboration: theirs on the left, mine on the right,
// a one-line reply box at the bottom. Terms never change here; only a counter changes them.
export function ThreadCard({
  messages,
  mySide,
  otherName,
  sending,
  onSend,
  inputId,
  initialBody,
  title,
  description,
  placeholder,
}: Props) {
  const [body, setBody] = useState(initialBody ?? "");
  const other = otherName ?? trans("proposals.side.OTHER");
  const hint = placeholder ?? trans("proposals.thread.replyTo", { name: other });
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <CardTitle className={common.cardTitle}>
          {title ?? trans("proposals.thread.title")}
        </CardTitle>
        <CardDescription>{description ?? trans("proposals.thread.body")}</CardDescription>
      </CardHeader>
      <CardContent className={common.stack}>
        {messages.length ? (
          <ul className={styles.list}>
            {messages.map((m) => {
              const mine = m.sender_side === mySide;
              const name = mine ? trans("proposals.thread.you") : other;
              return (
                <li
                  key={m.id}
                  className={mergeClassProp(styles.message, mine && styles.messageMine)}
                >
                  <span className={styles.meta}>
                    {!mine ? (
                      <span className={styles.avatar} aria-hidden>
                        {initials(name)}
                      </span>
                    ) : null}
                    <span className={styles.sender}>{name}</span>
                    <span className={common.hint}>· {when(m.created_at)}</span>
                  </span>
                  <p className={mergeClassProp(styles.bubble, mine && styles.bubbleMine)}>
                    {m.body}
                  </p>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className={common.hint}>{trans("proposals.thread.empty")}</p>
        )}
        <form
          className={styles.form}
          onSubmit={(event) => {
            event.preventDefault();
            const text = body.trim();
            if (!text) return;
            void onSend(text).then(() => setBody(""));
          }}
        >
          <Input
            id={inputId}
            value={body}
            onChange={(event) => setBody(event.target.value)}
            placeholder={hint}
            aria-label={hint}
            maxLength={2000}
          />
          <Button type="submit" disabled={sending || !body.trim()}>
            {sending ? <Spinner data-icon="inline-start" /> : <Send data-icon="inline-start" />}
            {trans("proposals.thread.send")}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
