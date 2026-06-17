import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { useParams, useNavigate } from "react-router-dom";
import axios from "axios";
import { useAuth, API } from "../App";
import { toast } from "sonner";
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "../components/ui/table";
import { Badge } from "../components/ui/badge";
import {
  ArrowLeft,
  Save,
  Download,
  Loader2,
  Bot,
  CheckCircle2
} from "lucide-react";

const OBSERVATION_SYMBOLS = [
  { value: "○", label: "○  No Defect" },
  { value: "×", label: "×  Defect found" },
  { value: "⊗", label: "⊗  Defect rectified" },
  { value: "/", label: "/  Not Applicable" },
];

const PACKING_OPTIONS = [
  { value: "Properly Done", label: "Properly Done" },
  { value: "Needs Attention", label: "Needs Attention" },
  { value: "Not Done", label: "Not Done" },
  { value: "/", label: "Not Applicable" },
];

const TOUCHUP_OPTIONS = [
  { value: "Not Required", label: "Not Required" },
  { value: "Done", label: "Done" },
  { value: "Pending", label: "Pending" },
  { value: "/", label: "Not Applicable" },
];

const INCLUSION_OPTIONS = [
  { value: "Included", label: "Included" },
  { value: "Not Included", label: "Not Included" },
  { value: "/", label: "Not Applicable" },
];

const INITIAL_SECTIONS = {
  sectionA: {
    title: "Section A - Mechanical Details & Test",
    backendKey: "mechanical",
    rows: [
      { sr: 1, particulars: "Arrangement of Components", observationType: "symbol", observation: "", remarks: "" },
      { sr: 2, particulars: "Controller Number", observationType: "text", observation: "", remarks: "" },
      { sr: 3, particulars: "Sensor Number", observationType: "text", observation: "", remarks: "" },
      { sr: 4, particulars: "Tag Plate Number", observationType: "text", observation: "", remarks: "" },
    ],
  },
  sectionB: {
    title: "Section B - Electrical Details & Test",
    backendKey: "electrical",
    rows: [
      { sr: 1, particulars: "Power Supply (input & output: 24V And 230V)", observationType: "symbol", observation: "", remarks: "" },
      { sr: 2, particulars: "Power On Check (Date and version)", observationType: "text", observation: "", remarks: "" },
    ],
  },
  sectionC: {
    title: "Section C - Technical Requirements",
    backendKey: "technical",
    rows: [
      { sr: 1, particulars: "Channel (single or dual)", observationType: "text", observation: "", remarks: "" },
      { sr: 2, particulars: "Sensors / Electrodes (pH, chlorine, turbidity)", observationType: "symbol", observation: "", remarks: "" },
      { sr: 3, particulars: "Outputs (1) 4-20 mA", observationType: "symbol", observation: "", remarks: "" },
      { sr: 4, particulars: "Outputs (1) RS485", observationType: "symbol", observation: "", remarks: "" },
      { sr: 5, particulars: "Check Chlorine, pH, and Turbidity in low and high Reading", observationType: "symbol", observation: "", remarks: "" },
    ],
  },
  sectionD: {
    title: "Section D - Packing Stage Checkpoints",
    backendKey: "packing",
    rows: [
      { sr: 1, particulars: "Visual Finish", observationType: "packing", observation: "", remarks: "" },
      { sr: 2, particulars: "Cleaning", observationType: "packing", observation: "", remarks: "" },
      { sr: 3, particulars: "Touch Up", observationType: "touchup", observation: "", remarks: "" },
      { sr: 4, particulars: "Sensor/Electrode Cleaning Kit", observationType: "inclusion", observation: "", remarks: "" },
      { sr: 5, particulars: "Sensor/Electrode Packing", observationType: "inclusion", observation: "", remarks: "" },
    ],
  },
};

export default function CustomQCReportPage() {
  const { testId } = useParams();
  const navigate = useNavigate();
  const { user, token } = useAuth();
  const headers = useMemo(() => ({ Authorization: `Bearer ${token}` }), [token]);

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [saved, setSaved] = useState(false);
  const [extractionStatus, setExtractionStatus] = useState("idle");

  const [generalDetails, setGeneralDetails] = useState({
    qcEngineer: "",
    dateOfInspection: "",
    customerName: "",
    customerPOWO: "",
    aslSONo: "",
    enclosureSerialNo: "",
  });

  const [sections, setSections] = useState(INITIAL_SECTIONS);
  const [reportTitle, setReportTitle] = useState("Water Analyser System Inspection Report");
  const [reportTemplate, setReportTemplate] = useState(null);

  const pollingRef = useRef(null);

  const mergeExtractedData = useCallback((extracted) => {
    if (!extracted) return;
    setSections((prev) => {
      const merged = JSON.parse(JSON.stringify(prev));
      const backendKeyToSection = {};
      Object.entries(merged).forEach(([k, s]) => {
        if (s.backendKey) backendKeyToSection[s.backendKey] = k;
      });
      Object.entries(extracted).forEach(([backendKey, indexMap]) => {
        const sectionKey = backendKeyToSection[backendKey];
        if (!sectionKey || !merged[sectionKey] || typeof indexMap !== "object") return;
        Object.entries(indexMap).forEach(([idxStr, value]) => {
          const idx = parseInt(idxStr, 10);
          if (!isNaN(idx) && idx < merged[sectionKey].rows.length && !merged[sectionKey].rows[idx].observation) {
            merged[sectionKey].rows[idx].observation = value;
          }
        });
      });
      return merged;
    });
  }, []);

  const pollExtractionStatus = useCallback(async () => {
    try {
      const response = await axios.get(
        `${API}/tests/${testId}/custom-qc-report/extraction-status`,
        { headers }
      );
      if (response.data.status === "complete") {
        setExtractionStatus("complete");
        if (response.data.extracted_data) {
          mergeExtractedData(response.data.extracted_data);
        }
        if (pollingRef.current) {
          clearInterval(pollingRef.current);
          pollingRef.current = null;
        }
      }
    } catch {
      if (pollingRef.current) {
        clearInterval(pollingRef.current);
        pollingRef.current = null;
      }
      setExtractionStatus("complete");
    }
  }, [testId, headers, mergeExtractedData]);

  const mapBackendToSections = useCallback((data) => {
    const VALID_SYMBOLS = ["○", "×", "⊗", "/"];
    setSections((prev) => {
      const merged = JSON.parse(JSON.stringify(prev));
      Object.entries(merged).forEach(([sectionKey, section]) => {
        const backendKey = section.backendKey;
        if (!backendKey) return;
        const items = data[backendKey];
        if (!items || !Array.isArray(items)) return;
        items.forEach((item, fallbackIdx) => {
          const idx = item.index ?? fallbackIdx;
          if (idx < section.rows.length) {
            let obs = item.observation || item.check_point_value || "";
            if (obs && !section.rows[idx].observation) {
              if (section.rows[idx].observationType === "symbol") {
                const firstSymbol = VALID_SYMBOLS.find((s) => obs.includes(s));
                obs = firstSymbol || obs;
              }
              section.rows[idx].observation = obs;
            }
            const rmk = item.remarks || "";
            if (rmk && !section.rows[idx].remarks) {
              section.rows[idx].remarks = rmk;
            }
          }
        });
      });
      return merged;
    });
  }, []);

  const buildSectionsFromTemplate = useCallback((apiSections, templateSections) => {
    const result = {};
    templateSections.forEach((sectionDef, sIdx) => {
      const key = `section${sIdx}`;
      result[key] = {
        title: sectionDef.title,
        backendKey: sectionDef.key,
        rows: (apiSections[sectionDef.key] || []).map((row, idx) => ({
          sr: idx + 1,
          particulars: row.check_point || sectionDef.rows?.[idx]?.particulars || "",
          observationType: row.observationType || sectionDef.rows?.[idx]?.observationType || "symbol",
          observation: row.observation || "",
          remarks: row.remarks || "",
        })),
      };
    });
    return result;
  }, []);

  useEffect(() => {
    const prepare = async () => {
      setLoading(true);
      try {
        const response = await axios.post(
          `${API}/tests/${testId}/custom-qc-report/prepare`,
          {},
          { headers }
        );
        const data = response.data;

        if (data.general_details) {
          setGeneralDetails((prev) => ({
            ...prev,
            qcEngineer: data.general_details.qc_engineer || prev.qcEngineer,
            dateOfInspection: data.general_details.date_of_inspection?.split("T")[0] || prev.dateOfInspection,
            customerName: data.general_details.customer_name || prev.customerName,
            customerPOWO: data.general_details.customer_po_wo || prev.customerPOWO,
            aslSONo: data.general_details.asl_so_no || prev.aslSONo,
            enclosureSerialNo: data.general_details.enclosure_serial_no || prev.enclosureSerialNo,
          }));
        }

        // Set report title if provided
        if (data.report_title) {
          setReportTitle(data.report_title);
        }

        // Check for template-driven format (sections dict + report_template)
        if (data.sections && data.report_template && data.report_template.sections) {
          setReportTemplate(data.report_template);
          const built = buildSectionsFromTemplate(data.sections, data.report_template.sections);
          setSections(built);
        } else {
          // Legacy format: use existing mapBackendToSections logic
          mapBackendToSections(data);
        }

        if (data.extraction_done) {
          setExtractionStatus("complete");
        } else {
          setExtractionStatus("extracting");
          pollingRef.current = setInterval(pollExtractionStatus, 3000);
        }

        if (data.previously_saved) {
          setSaved(true);
        }
      } catch (error) {
        toast.error("Failed to prepare report data");
      } finally {
        setLoading(false);
      }
    };

    prepare();

    return () => {
      if (pollingRef.current) {
        clearInterval(pollingRef.current);
      }
    };
  }, [testId, headers, pollExtractionStatus, mapBackendToSections, buildSectionsFromTemplate]);

  const updateGeneralDetail = (field, value) => {
    setGeneralDetails((prev) => ({ ...prev, [field]: value }));
    setSaved(false);
  };

  const updateSectionRow = (sectionKey, rowIndex, field, value) => {
    setSections((prev) => {
      const updated = JSON.parse(JSON.stringify(prev));
      updated[sectionKey].rows[rowIndex][field] = value;
      return updated;
    });
    setSaved(false);
  };

  const buildBackendPayload = () => {
    const payload = {
      general_details: {
        qc_engineer: generalDetails.qcEngineer,
        date_of_inspection: generalDetails.dateOfInspection,
        customer_name: generalDetails.customerName,
        customer_po_wo: generalDetails.customerPOWO,
        asl_so_no: generalDetails.aslSONo,
        enclosure_serial_no: generalDetails.enclosureSerialNo,
      },
    };

    if (reportTemplate) {
      // Template-driven format: send unified sections dict + metadata
      const sectionsDict = {};
      Object.entries(sections).forEach(([, section]) => {
        const beKey = section.backendKey;
        if (!beKey) return;
        sectionsDict[beKey] = (section.rows || []).map((row, idx) => ({
          sr_no: row.sr,
          particular: row.particulars,
          check_point: row.particulars,
          observation: row.observation || "",
          remarks: row.remarks || "",
          observationType: row.observationType || "symbol",
          index: idx,
        }));
      });
      payload.sections = sectionsDict;
      payload.report_title = reportTitle;
      payload.report_template = reportTemplate;
    } else {
      // Legacy format: top-level mechanical/electrical/technical/packing
      Object.entries(sections).forEach(([, section]) => {
        const beKey = section.backendKey;
        if (!beKey) return;
        payload[beKey] = (section.rows || []).map((row, idx) => ({
          sr_no: row.sr,
          particular: row.particulars,
          observation: row.observation || "",
          remarks: row.remarks || "",
          index: idx,
        }));
      });
    }

    return payload;
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      await axios.post(
        `${API}/tests/${testId}/custom-qc-report/save`,
        buildBackendPayload(),
        { headers }
      );
      setSaved(true);
      toast.success("Report saved successfully");
    } catch (error) {
      toast.error("Failed to save report");
    } finally {
      setSaving(false);
    }
  };

  const handleDownloadPdf = async () => {
    setDownloading(true);
    try {
      const response = await axios.get(
        `${API}/tests/${testId}/custom-qc-report/pdf`,
        { headers, responseType: "blob" }
      );

      const url = window.URL.createObjectURL(new Blob([response.data]));
      const link = document.createElement("a");
      link.href = url;
      link.setAttribute("download", `custom_qc_report_${testId}.pdf`);
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);

      toast.success("PDF downloaded successfully");
    } catch (error) {
      toast.error(error.response?.data?.detail || "Failed to download PDF");
    } finally {
      setDownloading(false);
    }
  };

  const backPath = user?.role === "quality_engineer" ? "/tester/reports" : "/admin/reports";

  const renderSectionTable = (sectionKey, section) => (
    <Card key={sectionKey}>
      <CardHeader>
        <CardTitle className="text-base">{section.title}</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="rounded-md border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-[60px]">SR. NO.</TableHead>
                <TableHead className="w-[250px]">PARTICULARS</TableHead>
                <TableHead>OBSERVATION</TableHead>
                <TableHead>REMARKS</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {section.rows.map((row, idx) => (
                <TableRow key={`${sectionKey}-${idx}`}>
                  <TableCell className="font-medium">{row.sr}</TableCell>
                  <TableCell>{row.particulars || <span className="text-muted-foreground">—</span>}</TableCell>
                  <TableCell>
                    {["symbol", "packing", "touchup", "inclusion"].includes(row.observationType) ? (
                      <Select
                        value={row.observation}
                        onValueChange={(val) => updateSectionRow(sectionKey, idx, "observation", val)}
                      >
                        <SelectTrigger className="w-[180px]">
                          <SelectValue placeholder="Select" />
                        </SelectTrigger>
                        <SelectContent>
                          {(row.observationType === "packing" ? PACKING_OPTIONS :
                            row.observationType === "touchup" ? TOUCHUP_OPTIONS :
                            row.observationType === "inclusion" ? INCLUSION_OPTIONS :
                            OBSERVATION_SYMBOLS
                          ).map((opt) => (
                            <SelectItem key={opt.value} value={opt.value}>
                              {opt.label}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    ) : (
                      <Input
                        value={row.observation}
                        onChange={(e) => updateSectionRow(sectionKey, idx, "observation", e.target.value)}
                        placeholder="Enter value"
                        className="w-[200px]"
                      />
                    )}
                  </TableCell>
                  <TableCell>
                    <Input
                      value={row.remarks}
                      onChange={(e) => updateSectionRow(sectionKey, idx, "remarks", e.target.value)}
                      placeholder="Remarks"
                      className="w-[200px]"
                    />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </CardContent>
    </Card>
  );

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-[400px]">
        <div className="animate-spin w-8 h-8 border-4 border-primary border-t-transparent rounded-full" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div className="flex items-center gap-4">
          <Button variant="ghost" size="sm" onClick={() => navigate(backPath)}>
            <ArrowLeft className="w-4 h-4 mr-2" />
            Back
          </Button>
          <div>
            <h2 className="text-2xl font-bold tracking-tight">Custom QC Report</h2>
            <p className="text-muted-foreground">{reportTitle}</p>
          </div>
        </div>
        {extractionStatus === "extracting" && (
          <Badge variant="secondary" className="gap-2 px-3 py-1.5">
            <Bot className="w-4 h-4 animate-pulse" />
            AI Extracting details...
          </Badge>
        )}
        {extractionStatus === "complete" && (
          <Badge className="gap-2 px-3 py-1.5 bg-emerald-500">
            <CheckCircle2 className="w-4 h-4" />
            Extraction Complete
          </Badge>
        )}
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">General Details</CardTitle>
        </CardHeader>
        <CardContent>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            <div className="space-y-2">
              <Label htmlFor="qcEngineer">QC Engineer</Label>
              <Input
                id="qcEngineer"
                value={generalDetails.qcEngineer}
                onChange={(e) => updateGeneralDetail("qcEngineer", e.target.value)}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="dateOfInspection">Date of Inspection</Label>
              <Input
                id="dateOfInspection"
                type="date"
                value={generalDetails.dateOfInspection}
                onChange={(e) => updateGeneralDetail("dateOfInspection", e.target.value)}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="customerName">Customer Name <span className="text-red-500">*</span></Label>
              <Input
                id="customerName"
                value={generalDetails.customerName}
                onChange={(e) => updateGeneralDetail("customerName", e.target.value)}
                placeholder="Enter customer name"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="customerPOWO">Customer PO / WO No & Date <span className="text-red-500">*</span></Label>
              <Input
                id="customerPOWO"
                value={generalDetails.customerPOWO}
                onChange={(e) => updateGeneralDetail("customerPOWO", e.target.value)}
                placeholder="Enter PO / WO number & date"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="aslSONo">ASL SO No. & Date <span className="text-red-500">*</span></Label>
              <Input
                id="aslSONo"
                value={generalDetails.aslSONo}
                onChange={(e) => updateGeneralDetail("aslSONo", e.target.value)}
                placeholder="Enter SO number & date"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="enclosureSerialNo">Enclosure Serial No.</Label>
              <Input
                id="enclosureSerialNo"
                value={generalDetails.enclosureSerialNo}
                onChange={(e) => updateGeneralDetail("enclosureSerialNo", e.target.value)}
              />
            </div>
          </div>
        </CardContent>
      </Card>

      {Object.entries(sections).map(([key, section]) => renderSectionTable(key, section))}

      <Card className="bg-muted/50">
        <CardContent className="py-4">
          <p className="text-sm text-muted-foreground">
            <span className="font-medium">Legend:</span>{" "}
            <span className="mx-2">{"○"} : No Defect</span>
            <span className="mx-2">{"×"} : Defect found</span>
            <span className="mx-2">{"⊗"} : The defect is rectified</span>
            <span className="mx-2">/ : Not Applicable</span>
          </p>
        </CardContent>
      </Card>

      <div className="flex items-center justify-end gap-3 pb-6">
        <Button onClick={handleSave} disabled={saving}>
          {saving ? (
            <Loader2 className="w-4 h-4 mr-2 animate-spin" />
          ) : (
            <Save className="w-4 h-4 mr-2" />
          )}
          Save
        </Button>
        <Button variant="outline" onClick={handleDownloadPdf} disabled={!saved || downloading}>
          {downloading ? (
            <Loader2 className="w-4 h-4 mr-2 animate-spin" />
          ) : (
            <Download className="w-4 h-4 mr-2" />
          )}
          Download PDF
        </Button>
      </div>
    </div>
  );
}
