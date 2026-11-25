import { ExternalLink } from "lucide-react";
import { useEffect } from "react";
import { useParams } from "react-router-dom";

import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { matchingService } from "@/services/Matching/matchingService";
import common from "@/common.module.scss";

import styles from "./BrandPublicPage.module.scss";

/** B16: the brand's public fields only. */
export function BrandPublicPage() {
  const { id = "" } = useParams();
  const brand = useApi(matchingService.brandPublic);
  const { execute } = brand;
  useEffect(() => {
    void execute(id);
  }, [execute, id]);

  if (brand.error) return <ErrorScreen error={brand.error} onRetry={() => void execute(id)} />;
  if (!brand.data) return <PageLoader />;
  const data = brand.data;
  return (
    <div className={styles.root}>
      <header className={styles.header}>
        <Avatar className={styles.logo}>
          {data.logo_uri && <AvatarImage src={data.logo_uri} alt="" />}
          <AvatarFallback>{data.brand_name.slice(0, 2).toUpperCase()}</AvatarFallback>
        </Avatar>
        <div className={common.stackTight}>
          <h1 className={common.pageTitle}>{data.brand_name}</h1>
          <p className={common.mutedText}>
            {[data.industry, data.city, data.country_code].filter(Boolean).join(" · ")}
          </p>
        </div>
      </header>
      {data.description && <p>{data.description}</p>}
      {data.vertical_name && (
        <p className={common.mutedText}>
          {trans("matching.brand.vertical", { vertical: data.vertical_name })}
        </p>
      )}
      <p>{trans("matching.brand.liveCampaigns", { count: data.live_campaigns })}</p>
      {data.website_url && (
        <a className={common.link} href={data.website_url} target="_blank" rel="noreferrer">
          {trans("matching.brand.website")} <ExternalLink aria-hidden className={common.iconSmall} />
        </a>
      )}
    </div>
  );
}

export { BrandPublicPage as Component };
