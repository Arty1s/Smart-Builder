"use client";

import PageHeader from "@/components/ui/PageHeader";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import Card from "@/components/ui/Card";
import Button from "@/components/ui/Button";
import Input from "@/components/ui/Input";
import MonthlyReportView from "@/components/efficiency/MonthlyReport";
import { getMonthlyReport } from "@/lib/costApi";
import type { MonthlyReport } from "@/lib/costApi";
import { ApiError } from "@/lib/api";

export default function MonthlyReportPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [month, setMonth] = useState<string>(new Date().toISOString().slice(0, 7));
  const [data, setData] = useState<MonthlyReport | null>(null);
  const [fetching, setFetching] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const load = async (m: string) => {
    setFetching(true);
    setError(null);
    try {
      const r = await getMonthlyReport(m);
      setData(r);
    } catch (e) {
      setData(null);
      if (e instanceof ApiError && e.status === 404) {
        setError(null);
      } else {
        setError(e instanceof Error ? e.message : "Failed to load monthly report");
      }
    } finally {
      setFetching(false);
    }
  };

  useEffect(() => {
    if (user) load(month);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.id]);

  if (loading) return <p>Loading...</p>;
  if (!user) return null;

  return (
    <div className="space-y-6">
      <PageHeader title="Monthly report" description="What you ran this month, what it cost, and how it compares." />
      <Card className="space-y-3">
        <div className="flex items-end gap-3">
          <div className="flex-1">
            <label className="text-sm text-[var(--text-secondary)]">Month (YYYY-MM)</label>
            <Input value={month} onChange={(e) => setMonth(e.target.value)} />
          </div>
          <Button onClick={() => load(month)} disabled={fetching}>
            {fetching ? "Loading..." : "Load"}
          </Button>
        </div>
      </Card>
      <MonthlyReportView data={data} loading={fetching} error={error} month={month} />
    </div>
  );
}
