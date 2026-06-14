import { Button } from "../ui/button";
import { Badge } from "../ui/badge";
import { ArrowLeft, Loader2, FileCheck, FileType, FileImage } from "lucide-react";

const TEST_STATUS_BADGE = {
  passed: "bg-emerald-500/10 text-emerald-600",
  failed: "bg-red-500/10 text-red-600",
};

export const VerificationHeader = ({
  test,
  completedCount,
  downloadingPdf,
  onBack,
  onDownloadPdf,
  onCompleteTest
}) => {
  return (
    <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4" data-testid="verification-header">
      <div className="flex items-center gap-4">
        <Button variant="ghost" size="icon" onClick={onBack} data-testid="back-btn">
          <ArrowLeft className="w-5 h-5" />
        </Button>
        <div>
          <h2 className="text-xl font-bold tracking-tight">{test.product_name}</h2>
          <p className="text-sm text-muted-foreground">
            SN: <span className="font-mono">{test.serial_number || "N/A"}</span> •
            {test.sensor_count} Sensor{test.sensor_count > 1 ? "s" : ""} •
            {test.power_supply}
          </p>
        </div>
      </div>

      <div className="flex items-center gap-2">
        {test.status !== "in_progress" && (
          <>
            <Button
              variant="outline"
              size="sm"
              onClick={() => onDownloadPdf(false)}
              disabled={downloadingPdf}
              data-testid="download-summary-btn"
              title="Summary Report (No Images)"
            >
              {downloadingPdf === 'summary' ? (
                <Loader2 className="w-4 h-4 mr-2 animate-spin" />
              ) : (
                <FileType className="w-4 h-4 mr-2" />
              )}
              Summary
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() => onDownloadPdf(true)}
              disabled={downloadingPdf}
              data-testid="download-full-btn"
              title="Full Report (With Images)"
            >
              {downloadingPdf === 'full' ? (
                <Loader2 className="w-4 h-4 mr-2 animate-spin" />
              ) : (
                <FileImage className="w-4 h-4 mr-2" />
              )}
              Full Report
            </Button>
          </>
        )}
        {test.status === "in_progress" && completedCount === test.total_steps && (
          <Button onClick={onCompleteTest} data-testid="complete-test-btn">
            <FileCheck className="w-4 h-4 mr-2" />
            Complete Test
          </Button>
        )}
        <Badge
          variant="outline"
          className={TEST_STATUS_BADGE[test.status] || "bg-amber-500/10 text-amber-600"}
        >
          {test.status.replace("_", " ")}
        </Badge>
      </div>
    </div>
  );
};
