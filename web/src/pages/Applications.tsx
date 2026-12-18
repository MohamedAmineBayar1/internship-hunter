import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { fileUrl, getApplications } from "../api";
import type { Application } from "../types";

const stages = ["shortlisted", "documents ready", "applied", "interview", "offer"];

export function Applications() {
  const [applications, setApplications] = useState<Application[]>([]);
  const [error, setError] = useState("");
  useEffect(() => { getApplications().then(setApplications).catch((reason: Error) => setError(`Could not load applications: ${reason.message}`)); }, []);
  return <section className="page-content"><h1>Applications</h1>{error && <p className="error-banner" role="alert">{error}</p>}
    <div className="pipeline">{stages.map((stage) => {
      const items = applications.filter((application) => {
        const hasDocuments = application.files.some((file) => file.endsWith(".docx"));
        if (stage === "documents ready") return hasDocuments && !["applied", "interview", "offer"].includes(application.status);
        if (stage === "shortlisted") return application.status === stage && !hasDocuments;
        return application.status === stage;
      });
      return <section className="pipeline-column" key={stage}><h2>{stage}<span>{items.length}</span></h2>{items.map((item) => <article className="pipeline-item" key={item.folder}>
        <Link to={`/offers/${item.jobid}`}><strong>{item.title}</strong></Link><p>{item.company}</p>
        {item.files.map((file) => <a className="file-link" href={fileUrl(item.jobid, file)} download key={file}>{file}</a>)}
      </article>)}</section>;
    })}</div>
    {!applications.length && !error && <p className="empty-state">No applications yet. Tailor an offer from Today or All offers to add documents.</p>}
  </section>;
}
