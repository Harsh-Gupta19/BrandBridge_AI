import { Copy, FileText } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { aiService } from "@/services/Ai/aiService";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./AiCards.module.scss";

/** E02 (brand: an invitation to the creator) and B12 (creator: a proposal to the brand): a first
 * draft the sender edits. Nothing is saved or sent; they copy it and send it themselves (human
 * approval). */
export function ProposalDraftCard({
  campaignId,
  creatorId,
  sender,
}: {
  campaignId: string;
  creatorId: string;
  sender: "brand" | "creator";
}) {
  const [subject, setSubject] = useState("");
  const [message, setMessage] = useState("");
  const [copied, setCopied] = useState(false);
  const draft = useApi(aiService.proposalDraft, {
    onSuccess: (data) => {
      setSubject(data.subject);
      setMessage(data.message);
      setCopied(false);
    },
  });
  const data = draft.data;

  const copy = async () => {
    await navigator.clipboard.writeText(`${subject}\n\n${message}`);
    setCopied(true);
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className={styles.title}>
          <FileText aria-hidden className={common.iconSmall} />
          {trans(sender === "brand" ? "ai.draft.titleBrand" : "ai.draft.titleCreator")}
        </CardTitle>
      </CardHeader>
      <CardContent className={common.stack}>
        <p className={common.mutedText}>
          {trans(sender === "brand" ? "ai.draft.descriptionBrand" : "ai.draft.descriptionCreator")}
        </p>
        <div className={common.rowWrap}>
          <Button
            variant={data ? "outline" : "default"}
            disabled={draft.isLoading}
            onClick={() => void draft.execute(campaignId, creatorId)}
          >
            {draft.isLoading && <Spinner />}
            {trans(draft.isLoading ? "ai.draft.writing" : data ? "ai.draft.again" : "ai.draft.create")}
          </Button>
          {data && (
            <Button variant="ghost" onClick={() => void copy()}>
              <Copy aria-hidden />
              {trans(copied ? "ai.draft.copied" : "ai.draft.copy")}
            </Button>
          )}
        </div>
        {draft.error && !draft.isLoading && (
          <p className={mergeClassProp(common.mutedText, styles.error)}>{trans("ai.draft.error")}</p>
        )}
        {data && (
          <div className={common.stackSmall}>
            <Label htmlFor="proposal-subject">{trans("ai.draft.subject")}</Label>
            <Input
              id="proposal-subject"
              value={subject}
              onChange={(event) => setSubject(event.target.value)}
            />
            <Label htmlFor="proposal-message">{trans("ai.draft.message")}</Label>
            <Textarea
              id="proposal-message"
              className={styles.message}
              value={message}
              onChange={(event) => setMessage(event.target.value)}
            />
            <p className={common.hint}>{data.source === "ai" ? trans("ai.draft.byAi") : data.note}</p>
            {data.guideline_sources.length > 0 && (
              <p className={common.hint}>
                {trans("ai.draft.usedGuidelines", { sources: data.guideline_sources.join(", ") })}
              </p>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
