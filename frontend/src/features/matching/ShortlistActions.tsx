import { Bookmark, BookmarkCheck, Send } from "lucide-react";

import { paths } from "@/app/paths";
import { Button } from "@/components/ui/button";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";

import { useShortlist } from "./useShortlist";

/** E02 / E04 actions: Shortlist toggles this creator on the campaign's shortlist; Invite adds them
 * and opens E05 for the whole shortlist. A creator left out of the ranking cannot be invited.
 * E04 (`profile`) shows Shortlist then Invite, E02 (`detail`) Invite then Add to shortlist. */
export function ShortlistActions({ campaignId, creatorId, ranked, layout = "profile" }: {
  campaignId: string;
  creatorId: string;
  ranked: boolean;
  layout?: "profile" | "detail";
}) {
  const shortlist = useShortlist(campaignId);
  const { navigateTo } = useAppNavigate();
  const on = shortlist.has(creatorId);
  const reason = ranked ? undefined : trans("matching.profile.notRanked");
  const toggle = (
    <Button variant="outline" aria-pressed={on} disabled={!ranked} title={reason} onClick={() => shortlist.set(creatorId, !on)}>
      {on ? <BookmarkCheck aria-hidden /> : <Bookmark aria-hidden />}
      {on
        ? trans("matching.profile.onShortlist")
        : layout === "detail"
          ? trans("matching.detail.shortlist")
          : trans("matching.profile.shortlisted")}
    </Button>
  );
  const invite = (
    <Button
      disabled={!ranked}
      title={reason}
      onClick={() => {
        shortlist.set(creatorId, true);
        navigateTo(paths.dashboard.campaignInvite(campaignId, [...new Set([...shortlist.ids, creatorId])]));
      }}
    >
      <Send aria-hidden />
      {trans("matching.profile.invite")}
    </Button>
  );
  return layout === "detail" ? (
    <>
      {invite}
      {toggle}
    </>
  ) : (
    <>
      {toggle}
      {invite}
    </>
  );
}
