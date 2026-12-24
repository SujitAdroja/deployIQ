import { Link } from "react-router-dom";
import { Card, Empty, ErrorBox, Loading, PageHeader, Status, Tag, Time } from "../components/ui";
import { useApi } from "../live";

export default function Incidents() {
  const { data, error, loading, reload } = useApi<any[]>("/api/incidents", ["incident", "investigation", "action"]);
  return (
    <div className="space-y-4">
      <PageHeader title="Incidents" sub="Opened automatically from failed deploys and bursts of similar browser errors." />
      {error && <ErrorBox error={error} retry={reload} />}
      <Card>
        {loading && !data ? <Loading /> : !data?.length ? <Empty>No incidents. Run a scenario from <Link to="/demo">Demo controls</Link> to create one.</Empty> : (
          <table className="w-full text-left text-[13.5px]">
            <thead className="text-xs text-muted"><tr className="border-b border-border">
              <th className="px-4 py-2 font-medium">#</th><th className="px-2 py-2 font-medium">Incident</th>
              <th className="px-2 py-2 font-medium">Status</th><th className="px-2 py-2 font-medium">Impact</th>
              <th className="px-2 py-2 font-medium">Cause</th><th className="px-4 py-2 font-medium">Opened</th></tr></thead>
            <tbody>
              {data.map((i) => (
                <tr key={i.id} className="border-b border-border last:border-0">
                  <td className="px-4 py-2 font-mono">{i.id}</td>
                  <td className="px-2 py-2"><Link to={`/incidents/${i.id}`} className="font-medium">{i.title}</Link></td>
                  <td className="px-2 py-2"><Status value={i.status} /></td>
                  <td className="px-2 py-2"><Status value={i.impact} /></td>
                  <td className="px-2 py-2">{i.investigation?.result_status ? <><Status value={i.investigation.result_status} /> <Tag>{i.investigation.engine}</Tag></> : <span className="text-muted">{i.investigation?.status ?? "-"}</span>}</td>
                  <td className="px-4 py-2"><Time iso={i.opened_at} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
