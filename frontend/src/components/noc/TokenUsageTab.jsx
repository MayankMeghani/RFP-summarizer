import { Card, CardContent, CardHeader, CardTitle } from "../ui/card";
import { Badge } from "../ui/badge";
import { Zap, TrendingUp, ArrowUpRight, Trash2 } from "lucide-react";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../ui/select";

const fmt = (n) => {
  if (n == null) return "—";
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return n.toLocaleString();
};

export const TokenUsageTab = ({ data, days, setDays }) => {
  if (!data) {
    return (
      <div className="flex items-center justify-center h-40 text-muted-foreground text-sm">
        No token usage data available yet. Token tracking starts from the next verification.
      </div>
    );
  }

  const { total, avg_per_test, by_product, deleted_tests, top_tests } = data;

  return (
    <div className="space-y-4" data-testid="token-usage-tab">
      {/* Period selector */}
      <div className="flex items-center justify-between">
        <p className="text-sm text-muted-foreground">
          AI token consumption — {days === 0 ? "today" : `last ${days} days`}.{" "}
          <span className="text-xs">Only tests run after token tracking was enabled are counted.</span>
        </p>
        <Select value={String(days)} onValueChange={(v) => setDays(parseInt(v))}>
          <SelectTrigger className="w-[140px]">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="0">Today</SelectItem>
            <SelectItem value="7">Last 7 days</SelectItem>
            <SelectItem value="30">Last 30 days</SelectItem>
            <SelectItem value="90">Last 90 days</SelectItem>
          </SelectContent>
        </Select>
      </div>

      {/* Summary cards */}
      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
            <CardTitle className="text-sm font-medium">Total Tokens</CardTitle>
            <Zap className="h-4 w-4 text-yellow-500" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold">{fmt(total.total_tokens)}</div>
            <p className="text-xs text-muted-foreground">{total.test_count} tests tracked</p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
            <CardTitle className="text-sm font-medium">Prompt Tokens</CardTitle>
            <ArrowUpRight className="h-4 w-4 text-blue-500" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold text-blue-600">{fmt(total.prompt_tokens)}</div>
            <p className="text-xs text-muted-foreground">
              {total.total_tokens ? Math.round((total.prompt_tokens / total.total_tokens) * 100) : 0}% of total
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
            <CardTitle className="text-sm font-medium">Output Tokens</CardTitle>
            <ArrowUpRight className="h-4 w-4 text-emerald-500 rotate-90" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold text-emerald-600">{fmt(total.output_tokens)}</div>
            <p className="text-xs text-muted-foreground">
              {total.total_tokens ? Math.round((total.output_tokens / total.total_tokens) * 100) : 0}% of total
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
            <CardTitle className="text-sm font-medium">Avg per Test</CardTitle>
            <TrendingUp className="h-4 w-4 text-muted-foreground" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold">{fmt(avg_per_test.total_tokens)}</div>
            <p className="text-xs text-muted-foreground">
              {fmt(avg_per_test.prompt_tokens)} in / {fmt(avg_per_test.output_tokens)} out
            </p>
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        {/* By product */}
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Tokens by Product</CardTitle>
          </CardHeader>
          <CardContent>
            {by_product.length === 0 ? (
              <p className="text-sm text-muted-foreground">No data</p>
            ) : (
              <div className="space-y-3">
                {by_product.map((p) => (
                  <div key={p.product_name} className="space-y-1">
                    <div className="flex items-center justify-between text-sm">
                      <span className="truncate max-w-[180px]" title={p.product_name}>{p.product_name}</span>
                      <div className="flex items-center gap-2 shrink-0">
                        <span className="text-xs text-muted-foreground">{p.test_count} tests</span>
                        <Badge variant="secondary">{fmt(p.total_tokens)}</Badge>
                      </div>
                    </div>
                    <div className="h-1.5 bg-muted rounded-full overflow-hidden">
                      <div
                        className="h-full bg-yellow-500 rounded-full"
                        style={{ width: `${total.total_tokens ? (p.total_tokens / total.total_tokens) * 100 : 0}%` }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        {/* Top tests */}
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Top Tests by Token Usage</CardTitle>
          </CardHeader>
          <CardContent>
            {top_tests.length === 0 ? (
              <p className="text-sm text-muted-foreground">No data</p>
            ) : (
              <div className="space-y-2">
                {top_tests.map((t, idx) => (
                  <div key={t.test_id} className="flex items-center justify-between text-sm">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="text-xs font-mono text-muted-foreground w-4 shrink-0">{idx + 1}</span>
                      <div className="min-w-0">
                        <p className="truncate font-medium" title={t.product_name}>{t.product_name}</p>
                        <p className="text-xs text-muted-foreground truncate">
                          {t.serial_number || t.test_id.slice(0, 8)} · {t.tester_name}
                        </p>
                      </div>
                    </div>
                    <Badge variant="outline" className="shrink-0 ml-2 font-mono">
                      {fmt(t.total_tokens)}
                    </Badge>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Deleted tests warning */}
      {deleted_tests.total_tokens > 0 && (
        <Card className="border-orange-200 bg-orange-50 dark:bg-orange-950/20 dark:border-orange-900">
          <CardContent className="pt-4">
            <div className="flex items-center gap-3">
              <Trash2 className="h-4 w-4 text-orange-500 shrink-0" />
              <div className="text-sm">
                <span className="font-medium text-orange-700 dark:text-orange-400">
                  {fmt(deleted_tests.total_tokens)} tokens
                </span>
                <span className="text-muted-foreground">
                  {" "}consumed by {deleted_tests.count} deleted test{deleted_tests.count !== 1 ? "s" : ""} (still counted above)
                </span>
              </div>
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
};
