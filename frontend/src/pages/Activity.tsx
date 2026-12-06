import { Badge } from "@/components/ui/badge";
import { Empty, PageHeader } from "@/components/ui/page";
import { usePid } from "@/lib/project";
import { useActivity } from "@/lib/queries";

/** `embedded`: inside the Project settings sheet, without the page header. */
export function ActivityPage({ embedded = false }: { embedded?: boolean }) {
  const pid = usePid();
  const { data: events } = useActivity(pid);
  return (
    <div className={embedded ? "" : "h-full overflow-y-auto"}>
      {!embedded && (
        <PageHeader
          title="Activity Log"
          description="An append-only record of what agents, the system and you did."
        />
      )}
      <div className={embedded ? "" : "p-4 sm:p-6"}>
        {events?.length === 0 && <Empty>No activity yet.</Empty>}
        <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-800">
          <table className="w-full text-left text-sm">
            <thead className="bg-zinc-50 text-xs text-zinc-500 dark:bg-zinc-900">
              <tr>
                <th className="px-3 py-2 font-medium">Time</th>
                <th className="px-3 py-2 font-medium">Actor</th>
                <th className="px-3 py-2 font-medium">Event</th>
                <th className="px-3 py-2 font-medium">Summary</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
              {events?.map((e) => (
                <tr key={e.id}>
                  <td className="px-3 py-1.5 text-xs whitespace-nowrap text-zinc-500">
                    {new Date(e.created_at).toLocaleString()}
                  </td>
                  <td className="px-3 py-1.5 text-xs whitespace-nowrap">
                    {e.actor === "human" ? "You" : e.actor === "system" ? "System" : "@" + e.actor}
                  </td>
                  <td className="px-3 py-1.5">
                    <Badge
                      tone={
                        e.type.startsWith("approval")
                          ? "amber"
                          : e.type.includes("fail") || e.type.includes("denied")
                            ? "red"
                            : "zinc"
                      }
                    >
                      {e.type}
                    </Badge>
                  </td>
                  <td className="px-3 py-1.5 text-xs">{e.summary}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
