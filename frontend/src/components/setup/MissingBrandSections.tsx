import { ArrowRight, CircleDashed } from "lucide-react";
import { Link } from "react-router-dom";

import {
  firstBrandStepOf,
  missingBrandSections,
  missingCompanyFields,
  pathForBrandStep,
} from "@/features/brands/setup/brandSetupFlow";
import { trans } from "@/i18n";
import { type BrandProfile, BrandSetupSection } from "@/services/Brands/types";

import styles from "./MissingBrandSections.module.scss";

/** What exactly is still open in a required section, in plain words. */
function whatsMissing(profile: BrandProfile | null, section: BrandSetupSection) {
  if (section === BrandSetupSection.Company) {
    const fields = missingCompanyFields(profile);
    return fields.length
      ? trans("brandSetup.complete.missingFields", {
          fields: fields.map((field) => trans(`brandSetup.complete.fields.${field}`)).join(", "),
        })
      : trans("brandSetup.complete.notSaved");
  }
  return trans("brandSetup.complete.addProduct");
}

// The required brand setup sections still open, each with what is missing and a link to its
// first screen. Shown on "Profile complete" before it is, and in front of the campaign flow.
export function MissingBrandSections({ profile }: { profile: BrandProfile | null }) {
  return (
    <ul className={styles.list}>
      {missingBrandSections(profile).map(({ section, titleKey }) => (
        <li key={section}>
          <Link to={pathForBrandStep(firstBrandStepOf(section))} className={styles.item}>
            <CircleDashed className={styles.icon} aria-hidden />
            <span className={styles.text}>
              <span className={styles.title}>{trans(titleKey)}</span>
              <span className={styles.hint}>{whatsMissing(profile, section)}</span>
            </span>
            <ArrowRight className={styles.arrow} aria-hidden />
          </Link>
        </li>
      ))}
    </ul>
  );
}
