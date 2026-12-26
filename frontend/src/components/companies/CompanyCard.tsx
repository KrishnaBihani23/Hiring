import { Link } from "react-router-dom";
import { formatDate } from "../../lib/format";
import { linkedInRecruiterSearchUrl } from "../../lib/linkedin";
import type { Company, CompanyContact } from "../../lib/types";

function SourceLink({ url }: { url: string }) {
  return (
    <a href={url} target="_blank" rel="noreferrer noopener" className="text-xs text-slate-500 underline hover:text-slate-700">
      source
    </a>
  );
}

function ContactLine({ contact }: { contact: CompanyContact }) {
  const value =
    contact.contact_type === "email" ? (
      <a href={`mailto:${contact.value}`} className="text-blue-700 hover:underline">{contact.value}</a>
    ) : contact.contact_type === "phone" ? (
      <a href={`tel:${contact.value.replace(/\s+/g, "")}`} className="text-blue-700 hover:underline">{contact.value}</a>
    ) : (
      <a href={contact.value} target="_blank" rel="noreferrer noopener" className="text-blue-700 hover:underline">Contact form</a>
    );
  return (
    <li className="flex flex-wrap items-baseline gap-x-2 text-sm">
      {value}
      {contact.contact_name && <span className="text-slate-600">({contact.contact_name})</span>}
      <SourceLink url={contact.source_url} />
    </li>
  );
}

interface CompanyCardProps {
  company: Company;
  extraActions?: React.ReactNode;
}

export function CompanyCard({ company, extraActions }: CompanyCardProps) {
  const hiring = company.contacts.filter((c) => c.contact_type === "email" && c.purpose === "hiring");
  const general = company.contacts.filter((c) => c.contact_type === "email" && c.purpose === "general");
  const phones = company.contacts.filter((c) => c.contact_type === "phone");
  const form = company.contacts.find((c) => c.contact_type === "contact_form");

  return (
    <li data-testid="company-card" className="space-y-3 rounded-lg border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="font-medium text-slate-900">
            {company.website ? (
              <a href={company.website} target="_blank" rel="noreferrer noopener" className="hover:underline">{company.name}</a>
            ) : (
              company.name
            )}
          </h3>
          <p className="text-sm text-slate-500">
            {[company.area, company.city].filter(Boolean).join(", ")}
            {company.industry_label && <> · {company.industry_label}</>}
            {company.company_type_label && company.company_type !== "employer" && (
              <> · <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-700">
                {company.company_type_label}
                {company.company_type_source_url && <> <SourceLink url={company.company_type_source_url} /></>}
              </span></>
            )}
            {" · "}
            {company.size_verified && company.size_source_url ? (
              <span>
                {company.size_label} <SourceLink url={company.size_source_url} />
              </span>
            ) : (
              <span className="italic">size not confirmed</span>
            )}
          </p>
        </div>
        <span className="text-xs text-slate-500">Last checked {formatDate(company.last_checked_at)}</span>
      </div>

      {company.description && (
        <p className="text-sm text-slate-700">
          {company.description} <span className="text-xs text-slate-400">(summary by AI from the company's website)</span>
        </p>
      )}

      <div>
        <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Official contacts</p>
        {hiring.length > 0 ? (
          <ul className="mt-1 space-y-0.5">
            <li className="text-xs text-slate-500">For hiring:</li>
            {hiring.map((c) => <ContactLine key={c.id} contact={c} />)}
          </ul>
        ) : (
          <p className="mt-1 text-sm text-slate-500">No HR email published on their website.</p>
        )}
        {(general.length > 0 || phones.length > 0 || form) && (
          <ul className="mt-1 space-y-0.5">
            {hiring.length > 0 && <li className="text-xs text-slate-500">General:</li>}
            {general.map((c) => <ContactLine key={c.id} contact={c} />)}
            {phones.map((c) => <ContactLine key={c.id} contact={c} />)}
            {form && <ContactLine contact={form} />}
          </ul>
        )}
        {hiring.length === 0 && general.length === 0 && phones.length === 0 && !form && (
          <p className="text-sm text-slate-500">No contact details published. Use their website.</p>
        )}
      </div>

      {company.pune_evidence_text && (
        <p className="text-xs text-slate-500">
          Pune office: "{company.pune_evidence_text}"{" "}
          {company.pune_evidence_url && <SourceLink url={company.pune_evidence_url} />}
        </p>
      )}

      <div className="flex flex-wrap items-center gap-3 text-sm">
        {company.careers_url && (
          <a href={company.careers_url} target="_blank" rel="noreferrer noopener" className="text-blue-700 hover:underline">
            Careers page
          </a>
        )}
        <Link to={`/jobs?company=${company.id}`} className="text-blue-700 hover:underline">
          {company.open_jobs} open job{company.open_jobs === 1 ? "" : "s"}
        </Link>
        <a href={linkedInRecruiterSearchUrl(company.name)} target="_blank" rel="noreferrer noopener"
          className="text-slate-700 hover:underline">
          Recruiters on LinkedIn
        </a>
        {extraActions}
      </div>
    </li>
  );
}
