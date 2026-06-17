import { useState, useEffect, useCallback, useMemo } from "react";
import axios from "axios";
import { useAuth, API } from "../App";
import { toast } from "sonner";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { Textarea } from "../components/ui/textarea";
import { Badge } from "../components/ui/badge";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../components/ui/select";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "../components/ui/dialog";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "../components/ui/table";
import { Switch } from "../components/ui/switch";
import {
  Plus,
  Pencil,
  Trash2,
  Layers,
  Droplets,
  Flame,
  Gauge,
  Thermometer,
  Zap,
  Wind,
  Loader2,
  FileText,
  ChevronDown,
  ChevronUp,
  X,
  Hash
} from "lucide-react";

const ICON_OPTIONS = [
  { value: "droplets", label: "Water", icon: Droplets },
  { value: "flame", label: "Gas/Fire", icon: Flame },
  { value: "gauge", label: "Pressure", icon: Gauge },
  { value: "thermometer", label: "Temperature", icon: Thermometer },
  { value: "zap", label: "Electrical", icon: Zap },
  { value: "wind", label: "Air/Wind", icon: Wind },
];

const getIconComponent = (iconName) => {
  const iconOption = ICON_OPTIONS.find(i => i.value === iconName);
  return iconOption ? iconOption.icon : Layers;
};

export default function ProductTypesPage() {
  const { token } = useAuth();
  const [productTypes, setProductTypes] = useState([]);
  const [loading, setLoading] = useState(true);
  const [showDialog, setShowDialog] = useState(false);
  const [editingType, setEditingType] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  
  const [formData, setFormData] = useState({
    name: "",
    code: "",
    description: "",
    icon: "droplets",
    has_sensor_config: false,
    has_power_config: false,
    default_sensor_options: [1, 2, 3],
    default_power_options: ["24W DC", "230W AC"],
    default_test_input_fields: [],
    default_phases: ["phase_1", "phase_2", "phase_3"],
    report_template: null,
  });
  const [showReportTemplate, setShowReportTemplate] = useState(false);
  const [newField, setNewField] = useState({ label: "", type: "text", required: true, placeholder: "", options: [] });
  const [newFieldOption, setNewFieldOption] = useState("");

  const [newSensor, setNewSensor] = useState("");
  const [newPower, setNewPower] = useState("");

  const headers = useMemo(() => ({ Authorization: `Bearer ${token}` }), [token]);

  const fetchProductTypes = useCallback(async () => {
    try {
      const response = await axios.get(`${API}/product-types`, { headers });
      setProductTypes(response.data);
    } catch (error) {
      toast.error("Failed to load product types");
    } finally {
      setLoading(false);
    }
  }, [headers]);

  useEffect(() => {
    fetchProductTypes();
  }, [fetchProductTypes]);

  const handleOpenDialog = (type = null) => {
    if (type) {
      setEditingType(type);
      setFormData({
        name: type.name,
        code: type.code,
        description: type.description,
        icon: type.icon,
        has_sensor_config: !!(type.default_sensor_options && type.default_sensor_options.length > 0),
        has_power_config: !!(type.default_power_options && type.default_power_options.length > 0),
        default_sensor_options: type.default_sensor_options || [1, 2, 3],
        default_power_options: type.default_power_options || ["24W DC", "230W AC"],
        default_test_input_fields: type.default_test_input_fields || [],
        default_phases: type.default_phases,
        report_template: type.report_template || null,
      });
      setNewField({ label: "", type: "text", required: true, placeholder: "", options: [] });
      setNewFieldOption("");
      setShowReportTemplate(!!type.report_template);
    } else {
      setEditingType(null);
      setFormData({
        name: "",
        code: "",
        description: "",
        icon: "droplets",
        has_sensor_config: false,
        has_power_config: false,
        default_sensor_options: [1, 2, 3],
        default_power_options: ["24W DC", "230W AC"],
        default_test_input_fields: [],
        default_phases: ["phase_1", "phase_2", "phase_3"],
        report_template: null,
      });
      setNewField({ label: "", type: "text", required: true, placeholder: "", options: [] });
      setNewFieldOption("");
      setShowReportTemplate(false);
    }
    setShowDialog(true);
  };

  const handleSubmit = async () => {
    if (!formData.name.trim()) {
      toast.error("Name is required");
      return;
    }
    if (!formData.code.trim()) {
      toast.error("Code is required");
      return;
    }

    if (formData.report_template) {
      for (const section of formData.report_template.sections || []) {
        for (const row of section.rows || []) {
          if (!row.particulars?.trim()) {
            toast.error(`Section "${section.title}" has a row with an empty check item name`);
            return;
          }
        }
      }
    }

    setSubmitting(true);
    try {
      const { has_sensor_config, has_power_config, ...payload } = formData;
      if (!has_sensor_config) payload.default_sensor_options = null;
      if (!has_power_config) payload.default_power_options = null;
      if (editingType) {
        await axios.put(`${API}/product-types/${editingType.id}`, payload, { headers });
        toast.success("Product type updated");
      } else {
        await axios.post(`${API}/product-types`, payload, { headers });
        toast.success("Product type created");
      }
      setShowDialog(false);
      fetchProductTypes();
    } catch (error) {
      toast.error(error.response?.data?.detail || "Operation failed");
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async (id) => {
    if (!window.confirm("Are you sure? Products using this type will be affected.")) return;
    
    try {
      await axios.delete(`${API}/product-types/${id}`, { headers });
      toast.success("Product type deleted");
      fetchProductTypes();
    } catch (error) {
      toast.error(error.response?.data?.detail || "Failed to delete");
    }
  };

  const addSensorOption = () => {
    const num = parseInt(newSensor);
    if (!isNaN(num) && num > 0 && !formData.default_sensor_options.includes(num)) {
      setFormData({
        ...formData,
        default_sensor_options: [...formData.default_sensor_options, num].sort((a, b) => a - b)
      });
      setNewSensor("");
    }
  };

  const removeSensorOption = (sensor) => {
    if (formData.default_sensor_options.length > 1) {
      setFormData({
        ...formData,
        default_sensor_options: formData.default_sensor_options.filter(s => s !== sensor)
      });
    }
  };

  const addPowerOption = () => {
    if (newPower.trim() && !formData.default_power_options.includes(newPower.trim())) {
      setFormData({
        ...formData,
        default_power_options: [...formData.default_power_options, newPower.trim()]
      });
      setNewPower("");
    }
  };

  const removePowerOption = (power) => {
    if (formData.default_power_options.length > 1) {
      setFormData({
        ...formData,
        default_power_options: formData.default_power_options.filter(p => p !== power)
      });
    }
  };

  const generateCode = (name) => {
    return name.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '');
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-[400px]">
        <div className="animate-spin w-8 h-8 border-4 border-primary border-t-transparent rounded-full" />
      </div>
    );
  }

  return (
    <div className="space-y-6" data-testid="product-types-page">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-2xl font-bold tracking-tight">Product Types</h2>
          <p className="text-muted-foreground">Define product categories and their default configurations</p>
        </div>
        
        <Dialog open={showDialog} onOpenChange={setShowDialog}>
          <DialogTrigger asChild>
            <Button onClick={() => handleOpenDialog()} data-testid="add-product-type-btn">
              <Plus className="w-4 h-4 mr-2" />
              Add Product Type
            </Button>
          </DialogTrigger>
          <DialogContent className="sm:max-w-[650px]">
            <DialogHeader>
              <DialogTitle>{editingType ? "Edit Product Type" : "Add New Product Type"}</DialogTitle>
              <DialogDescription>
                Define a product category with default sensor and power options
              </DialogDescription>
            </DialogHeader>
            
            <div className="space-y-4 py-4 max-h-[60vh] overflow-y-auto">
              <div className="grid grid-cols-2 gap-4">
                <div className="space-y-2">
                  <Label htmlFor="name">Name</Label>
                  <Input
                    id="name"
                    placeholder="e.g., Water Analyzer"
                    value={formData.name}
                    onChange={(e) => {
                      setFormData({ 
                        ...formData, 
                        name: e.target.value,
                        code: editingType ? formData.code : generateCode(e.target.value)
                      });
                    }}
                    data-testid="type-name-input"
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="code">Code</Label>
                  <Input
                    id="code"
                    placeholder="e.g., water_analyzer"
                    value={formData.code}
                    onChange={(e) => setFormData({ ...formData, code: e.target.value })}
                    className="font-mono"
                    disabled={!!editingType}
                    data-testid="type-code-input"
                  />
                </div>
              </div>

              <div className="space-y-2">
                <Label htmlFor="description">Description</Label>
                <Textarea
                  id="description"
                  placeholder="Describe this product type..."
                  value={formData.description}
                  onChange={(e) => setFormData({ ...formData, description: e.target.value })}
                  rows={2}
                  data-testid="type-description-input"
                />
              </div>

              <div className="space-y-2">
                <Label>Icon</Label>
                <div className="grid grid-cols-6 gap-2">
                  {ICON_OPTIONS.map((option) => {
                    const IconComp = option.icon;
                    return (
                      <Button
                        key={option.value}
                        type="button"
                        variant={formData.icon === option.value ? "default" : "outline"}
                        size="icon"
                        className="h-10 w-full"
                        onClick={() => setFormData({ ...formData, icon: option.value })}
                        title={option.label}
                      >
                        <IconComp className="w-5 h-5" />
                      </Button>
                    );
                  })}
                </div>
              </div>

              {/* Sensor Config Toggle */}
              <div className="flex items-center justify-between rounded-lg border p-3">
                <div className="space-y-0.5">
                  <Label className="flex items-center gap-2">
                    <Hash className="w-4 h-4 text-blue-500" />
                    Sensor Count Config
                  </Label>
                  <p className="text-xs text-muted-foreground">
                    Enable if products require sensor count selection at test time
                  </p>
                </div>
                <Switch
                  checked={formData.has_sensor_config}
                  onCheckedChange={(checked) => setFormData({ ...formData, has_sensor_config: checked })}
                />
              </div>

              {formData.has_sensor_config && (
                <div className="space-y-2 pl-1">
                  <Label>Default Sensor Options</Label>
                  <div className="flex flex-wrap gap-2 mb-2">
                    {formData.default_sensor_options.map((sensor) => (
                      <Badge
                        key={sensor}
                        variant="secondary"
                        className="cursor-pointer hover:bg-destructive hover:text-destructive-foreground"
                        onClick={() => removeSensorOption(sensor)}
                      >
                        {sensor} sensor{sensor > 1 ? 's' : ''} ×
                      </Badge>
                    ))}
                  </div>
                  <div className="flex gap-2">
                    <Input
                      type="number"
                      min="1"
                      placeholder="Add sensor count"
                      value={newSensor}
                      onChange={(e) => setNewSensor(e.target.value)}
                      className="w-32"
                      onKeyDown={(e) => e.key === "Enter" && addSensorOption()}
                    />
                    <Button type="button" variant="outline" size="sm" onClick={addSensorOption}>Add</Button>
                  </div>
                </div>
              )}

              {/* Power Config Toggle */}
              <div className="flex items-center justify-between rounded-lg border p-3">
                <div className="space-y-0.5">
                  <Label className="flex items-center gap-2">
                    <Zap className="w-4 h-4 text-amber-500" />
                    Power Supply Config
                  </Label>
                  <p className="text-xs text-muted-foreground">
                    Enable if products require power supply selection at test time
                  </p>
                </div>
                <Switch
                  checked={formData.has_power_config}
                  onCheckedChange={(checked) => setFormData({ ...formData, has_power_config: checked })}
                />
              </div>

              {formData.has_power_config && (
                <div className="space-y-2 pl-1">
                  <Label>Default Power Options</Label>
                  <div className="flex flex-wrap gap-2 mb-2">
                    {formData.default_power_options.map((power) => (
                      <Badge
                        key={power}
                        variant="secondary"
                        className="cursor-pointer hover:bg-destructive hover:text-destructive-foreground"
                        onClick={() => removePowerOption(power)}
                      >
                        {power} ×
                      </Badge>
                    ))}
                  </div>
                  <div className="flex gap-2">
                    <Input
                      placeholder="e.g., 48W DC"
                      value={newPower}
                      onChange={(e) => setNewPower(e.target.value)}
                      className="flex-1"
                      onKeyDown={(e) => e.key === "Enter" && addPowerOption()}
                    />
                    <Button type="button" variant="outline" size="sm" onClick={addPowerOption}>Add</Button>
                  </div>
                </div>
              )}

              {/* Test Input Fields */}
              <div className="space-y-3 border-t pt-4">
                <Label className="flex items-center gap-2 text-sm font-semibold">
                  <FileText className="w-4 h-4 text-purple-500" />
                  Test Input Fields
                  <span className="text-xs text-muted-foreground font-normal">
                    (QC engineer fills these when starting a test)
                  </span>
                </Label>

                {formData.default_test_input_fields.length > 0 && (
                  <div className="space-y-2">
                    {formData.default_test_input_fields.map((field, idx) => (
                      <div key={idx} className="flex items-center gap-2 bg-muted/50 rounded-lg px-3 py-2">
                        <div className="flex-1 min-w-0">
                          <p className="text-sm font-medium truncate">{field.label}</p>
                          <p className="text-xs text-muted-foreground font-mono">{field.key} · {field.type}{field.type === "select" && field.options?.length ? ` (${field.options.length} options)` : ""}{field.required ? " · required" : ""}</p>
                        </div>
                        <Button
                          type="button" variant="ghost" size="icon" className="h-7 w-7 shrink-0"
                          onClick={() => setFormData({
                            ...formData,
                            default_test_input_fields: formData.default_test_input_fields.filter((_, i) => i !== idx)
                          })}
                        >
                          <X className="w-3 h-3" />
                        </Button>
                      </div>
                    ))}
                  </div>
                )}

                <div className="grid grid-cols-2 gap-2">
                  <div className="space-y-1">
                    <Label className="text-xs">Field Label</Label>
                    <Input
                      placeholder="e.g., Batch Number"
                      value={newField.label}
                      onChange={(e) => setNewField({ ...newField, label: e.target.value })}
                      className="h-8 text-sm"
                    />
                  </div>
                  <div className="space-y-1">
                    <Label className="text-xs">Type</Label>
                    <Select value={newField.type} onValueChange={(v) => setNewField({ ...newField, type: v, options: [] })}>
                      <SelectTrigger className="h-8 text-sm"><SelectValue /></SelectTrigger>
                      <SelectContent>
                        <SelectItem value="text">Text</SelectItem>
                        <SelectItem value="number">Number</SelectItem>
                        <SelectItem value="select">Select (predefined options)</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                  {newField.type !== "select" && (
                    <div className="space-y-1 col-span-2">
                      <Label className="text-xs">Placeholder (optional hint for QC engineer)</Label>
                      <Input
                        placeholder="e.g., Enter batch number from label"
                        value={newField.placeholder}
                        onChange={(e) => setNewField({ ...newField, placeholder: e.target.value })}
                        className="h-8 text-sm"
                      />
                    </div>
                  )}
                  {newField.type === "select" && (
                    <div className="space-y-1 col-span-2">
                      <Label className="text-xs">Predefined Options</Label>
                      {newField.options.length > 0 && (
                        <div className="flex flex-wrap gap-1 mb-1">
                          {newField.options.map((opt) => (
                            <Badge
                              key={opt}
                              variant="secondary"
                              className="cursor-pointer hover:bg-destructive hover:text-destructive-foreground text-xs"
                              onClick={() => setNewField({ ...newField, options: newField.options.filter(o => o !== opt) })}
                            >
                              {opt} ×
                            </Badge>
                          ))}
                        </div>
                      )}
                      <div className="flex gap-2">
                        <Input
                          placeholder="e.g., Option A"
                          value={newFieldOption}
                          onChange={(e) => setNewFieldOption(e.target.value)}
                          className="h-8 text-sm flex-1"
                          onKeyDown={(e) => {
                            if (e.key === "Enter" && newFieldOption.trim() && !newField.options.includes(newFieldOption.trim())) {
                              setNewField({ ...newField, options: [...newField.options, newFieldOption.trim()] });
                              setNewFieldOption("");
                            }
                          }}
                        />
                        <Button
                          type="button" variant="outline" size="sm"
                          onClick={() => {
                            if (newFieldOption.trim() && !newField.options.includes(newFieldOption.trim())) {
                              setNewField({ ...newField, options: [...newField.options, newFieldOption.trim()] });
                              setNewFieldOption("");
                            }
                          }}
                        >Add</Button>
                      </div>
                    </div>
                  )}
                </div>
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <Switch
                      checked={newField.required}
                      onCheckedChange={(v) => setNewField({ ...newField, required: v })}
                    />
                    <Label className="text-xs">Required field</Label>
                  </div>
                  <Button
                    type="button" variant="outline" size="sm"
                    onClick={() => {
                      if (!newField.label.trim()) return;
                      if (newField.type === "select" && newField.options.length < 2) {
                        toast.error("Select fields need at least 2 options");
                        return;
                      }
                      const key = newField.label.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '');
                      if (formData.default_test_input_fields.some(f => f.key === key)) {
                        toast.error("A field with this label already exists");
                        return;
                      }
                      setFormData({
                        ...formData,
                        default_test_input_fields: [...formData.default_test_input_fields, { ...newField, key }]
                      });
                      setNewField({ label: "", type: "text", required: true, placeholder: "", options: [] });
                      setNewFieldOption("");
                    }}
                  >
                    <Plus className="w-3 h-3 mr-1" /> Add Field
                  </Button>
                </div>
              </div>

              <div className="space-y-2 border-t pt-4">
                <div className="flex items-center justify-between">
                  <Label className="flex items-center gap-2">
                    <FileText className="w-4 h-4" />
                    Custom QC Report Template
                  </Label>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => {
                      if (!showReportTemplate) {
                        if (!formData.report_template) {
                          setFormData({
                            ...formData,
                            report_template: {
                              title: `${formData.name || "Product"} Inspection Report`,
                              company: "AXIS SOLUTIONS LIMITED",
                              sections: [
                                { key: "section_a", title: "Section A", rows: [{ particulars: "", observationType: "symbol" }] },
                              ],
                            },
                          });
                        }
                        setShowReportTemplate(true);
                      } else {
                        setShowReportTemplate(false);
                      }
                    }}
                  >
                    {showReportTemplate ? <ChevronUp className="w-4 h-4 mr-1" /> : <ChevronDown className="w-4 h-4 mr-1" />}
                    {showReportTemplate ? "Collapse" : formData.report_template ? "Edit Template" : "Add Template"}
                  </Button>
                </div>

                {showReportTemplate && formData.report_template && (
                  <div className="space-y-3 bg-muted/50 p-3 rounded-lg">
                    <div className="grid grid-cols-2 gap-3">
                      <div className="space-y-1">
                        <Label className="text-xs">Report Title</Label>
                        <Input
                          value={formData.report_template.title || ""}
                          onChange={(e) => setFormData({
                            ...formData,
                            report_template: { ...formData.report_template, title: e.target.value },
                          })}
                          placeholder="e.g., Water Analyser Inspection Report"
                          className="h-8 text-sm"
                        />
                      </div>
                      <div className="space-y-1">
                        <Label className="text-xs">Company Name</Label>
                        <Input
                          value={formData.report_template.company || ""}
                          onChange={(e) => setFormData({
                            ...formData,
                            report_template: { ...formData.report_template, company: e.target.value },
                          })}
                          placeholder="e.g., AXIS SOLUTIONS LIMITED"
                          className="h-8 text-sm"
                        />
                      </div>
                    </div>

                    {(formData.report_template.sections || []).map((section, sIdx) => (
                      <div key={sIdx} className="border rounded p-2 bg-background space-y-2">
                        <div className="flex items-center gap-2">
                          <Input
                            value={section.title}
                            onChange={(e) => {
                              const updated = [...formData.report_template.sections];
                              updated[sIdx] = { ...updated[sIdx], title: e.target.value };
                              setFormData({ ...formData, report_template: { ...formData.report_template, sections: updated } });
                            }}
                            placeholder="Section title"
                            className="h-7 text-sm flex-1"
                          />
                          <Input
                            value={section.key}
                            onChange={(e) => {
                              const updated = [...formData.report_template.sections];
                              updated[sIdx] = { ...updated[sIdx], key: e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, '_') };
                              setFormData({ ...formData, report_template: { ...formData.report_template, sections: updated } });
                            }}
                            placeholder="key"
                            className="h-7 text-xs font-mono w-24"
                          />
                          <Button
                            type="button" variant="ghost" size="icon" className="h-7 w-7"
                            onClick={() => {
                              const updated = formData.report_template.sections.filter((_, i) => i !== sIdx);
                              setFormData({ ...formData, report_template: { ...formData.report_template, sections: updated } });
                            }}
                          >
                            <X className="w-3 h-3" />
                          </Button>
                        </div>

                        {(section.rows || []).map((row, rIdx) => (
                          <div key={rIdx} className="flex items-center gap-1 ml-4">
                            <span className="text-xs text-muted-foreground w-4">{rIdx + 1}</span>
                            <Input
                              value={row.particulars}
                              onChange={(e) => {
                                const updated = [...formData.report_template.sections];
                                const rows = [...updated[sIdx].rows];
                                rows[rIdx] = { ...rows[rIdx], particulars: e.target.value };
                                updated[sIdx] = { ...updated[sIdx], rows };
                                setFormData({ ...formData, report_template: { ...formData.report_template, sections: updated } });
                              }}
                              placeholder="Check item name"
                              className="h-7 text-xs flex-1"
                            />
                            <Select
                              value={row.observationType}
                              onValueChange={(val) => {
                                const updated = [...formData.report_template.sections];
                                const rows = [...updated[sIdx].rows];
                                rows[rIdx] = { ...rows[rIdx], observationType: val };
                                updated[sIdx] = { ...updated[sIdx], rows };
                                setFormData({ ...formData, report_template: { ...formData.report_template, sections: updated } });
                              }}
                            >
                              <SelectTrigger className="h-7 w-24 text-xs">
                                <SelectValue />
                              </SelectTrigger>
                              <SelectContent>
                                <SelectItem value="symbol">Pass/Fail</SelectItem>
                                <SelectItem value="text">Text</SelectItem>
                                <SelectItem value="packing">Packing</SelectItem>
                                <SelectItem value="touchup">Touch Up</SelectItem>
                                <SelectItem value="inclusion">Included</SelectItem>
                              </SelectContent>
                            </Select>
                            <Button
                              type="button" variant="ghost" size="icon" className="h-6 w-6"
                              onClick={() => {
                                const updated = [...formData.report_template.sections];
                                const rows = updated[sIdx].rows.filter((_, i) => i !== rIdx);
                                updated[sIdx] = { ...updated[sIdx], rows };
                                setFormData({ ...formData, report_template: { ...formData.report_template, sections: updated } });
                              }}
                            >
                              <X className="w-3 h-3" />
                            </Button>
                          </div>
                        ))}

                        <Button
                          type="button" variant="ghost" size="sm" className="ml-4 h-6 text-xs"
                          onClick={() => {
                            const updated = [...formData.report_template.sections];
                            const rows = [...updated[sIdx].rows, { particulars: "", observationType: "symbol" }];
                            updated[sIdx] = { ...updated[sIdx], rows };
                            setFormData({ ...formData, report_template: { ...formData.report_template, sections: updated } });
                          }}
                        >
                          <Plus className="w-3 h-3 mr-1" /> Add Row
                        </Button>
                      </div>
                    ))}

                    <div className="flex gap-2">
                      <Button
                        type="button" variant="outline" size="sm" className="text-xs"
                        onClick={() => {
                          const sections = [...(formData.report_template.sections || [])];
                          const letter = String.fromCharCode(65 + sections.length);
                          sections.push({
                            key: `section_${letter.toLowerCase()}`,
                            title: `Section ${letter}`,
                            rows: [{ particulars: "", observationType: "symbol" }],
                          });
                          setFormData({ ...formData, report_template: { ...formData.report_template, sections } });
                        }}
                      >
                        <Plus className="w-3 h-3 mr-1" /> Add Section
                      </Button>
                      <Button
                        type="button" variant="ghost" size="sm" className="text-xs text-destructive"
                        onClick={() => {
                          setFormData({ ...formData, report_template: null });
                          setShowReportTemplate(false);
                        }}
                      >
                        Remove Template
                      </Button>
                    </div>
                  </div>
                )}
              </div>
            </div>

            <DialogFooter>
              <Button variant="outline" onClick={() => setShowDialog(false)}>Cancel</Button>
              <Button onClick={handleSubmit} disabled={submitting} data-testid="save-type-btn">
                {submitting && <Loader2 className="w-4 h-4 mr-2 animate-spin" />}
                {editingType ? "Update" : "Create"}
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </div>

      {/* Product Types Grid */}
      {productTypes.length === 0 ? (
        <Card>
          <CardContent className="py-12">
            <div className="text-center">
              <Layers className="w-12 h-12 mx-auto mb-4 text-muted-foreground opacity-50" />
              <p className="text-muted-foreground">No product types yet</p>
              <p className="text-sm text-muted-foreground">Add product types to categorize your products</p>
            </div>
          </CardContent>
        </Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {productTypes.map((type) => {
            const IconComp = getIconComponent(type.icon);
            return (
              <Card key={type.id} className="card-hover" data-testid={`type-card-${type.code}`}>
                <CardHeader className="pb-3">
                  <div className="flex items-start justify-between">
                    <div className="flex items-center gap-3">
                      <div className="p-2 rounded-lg bg-primary/10">
                        <IconComp className="w-5 h-5 text-primary" />
                      </div>
                      <div>
                        <CardTitle className="text-base">{type.name}</CardTitle>
                        <code className="text-xs text-muted-foreground">{type.code}</code>
                      </div>
                    </div>
                    <div className="flex gap-1">
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8"
                        onClick={() => handleOpenDialog(type)}
                        data-testid={`edit-type-${type.code}`}
                      >
                        <Pencil className="w-4 h-4" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8 text-destructive hover:text-destructive"
                        onClick={() => handleDelete(type.id)}
                        data-testid={`delete-type-${type.code}`}
                      >
                        <Trash2 className="w-4 h-4" />
                      </Button>
                    </div>
                  </div>
                </CardHeader>
                <CardContent className="pt-0">
                  <p className="text-sm text-muted-foreground mb-3">{type.description}</p>
                  
                  <div className="space-y-2">
                    <div>
                      <p className="text-xs font-medium text-muted-foreground mb-1">Sensors</p>
                      {type.default_sensor_options && type.default_sensor_options.length > 0 ? (
                        <div className="flex flex-wrap gap-1">
                          {type.default_sensor_options.map((s) => (
                            <Badge key={s} variant="outline" className="text-xs font-mono">{s}</Badge>
                          ))}
                        </div>
                      ) : (
                        <span className="text-xs text-muted-foreground">—</span>
                      )}
                    </div>
                    <div>
                      <p className="text-xs font-medium text-muted-foreground mb-1">Power Options</p>
                      {type.default_power_options && type.default_power_options.length > 0 ? (
                        <div className="flex flex-wrap gap-1">
                          {type.default_power_options.map((p) => (
                            <Badge key={p} variant="outline" className="text-xs">{p}</Badge>
                          ))}
                        </div>
                      ) : (
                        <span className="text-xs text-muted-foreground">—</span>
                      )}
                    </div>
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
