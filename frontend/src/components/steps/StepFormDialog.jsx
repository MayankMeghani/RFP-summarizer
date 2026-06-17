import { useState } from "react";
import { Button } from "../ui/button";
import { Input } from "../ui/input";
import { Label } from "../ui/label";
import { Textarea } from "../ui/textarea";
import { Badge } from "../ui/badge";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../ui/select";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "../ui/dialog";
import { ScrollArea } from "../ui/scroll-area";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "../ui/tooltip";
import { Switch } from "../ui/switch";
import { Upload, Loader2, HelpCircle, Brain, ShieldAlert, Plus, X, GitBranch } from "lucide-react";

export const StepFormDialog = ({
  open,
  onOpenChange,
  editingStep,
  formData,
  setFormData,
  phases,
  cvTemplates,
  fileInputRef,
  submitting,
  onImageUpload,
  onPhaseChange,
  onSubmit,
  productInputFields = []
}) => {
  const [newExpKey, setNewExpKey] = useState("");
  const [newExpVal, setNewExpVal] = useState("");

  const [showRuleForm, setShowRuleForm] = useState(false);
  const [newRule, setNewRule] = useState({ when_field: "", when_value: "", pass_criteria: "", expected_values: {} });
  const [newRuleExpKey, setNewRuleExpKey] = useState("");
  const [newRuleExpVal, setNewRuleExpVal] = useState("");

  const addRuleExpectedValue = () => {
    const key = newRuleExpKey.trim();
    if (!key) return;
    const parsed = newRuleExpVal === "true" ? true : newRuleExpVal === "false" ? false : isNaN(newRuleExpVal) || newRuleExpVal === "" ? newRuleExpVal : Number(newRuleExpVal);
    setNewRule({ ...newRule, expected_values: { ...newRule.expected_values, [key]: parsed } });
    setNewRuleExpKey("");
    setNewRuleExpVal("");
  };

  const commitRule = () => {
    if (!newRule.when_field.trim() || !newRule.when_value.trim()) return;
    if (!newRule.pass_criteria.trim() && Object.keys(newRule.expected_values).length === 0) return;
    const rules = [...(formData.conditional_expected_values || []), { ...newRule }];
    setFormData({ ...formData, conditional_expected_values: rules });
    setNewRule({ when_field: "", when_value: "", pass_criteria: "", expected_values: {} });
    setNewRuleExpKey("");
    setNewRuleExpVal("");
    setShowRuleForm(false);
  };

  const canCommitRule = newRule.when_field.trim() && newRule.when_value.trim() &&
    (newRule.pass_criteria.trim() || Object.keys(newRule.expected_values).length > 0);

  const removeRule = (idx) => {
    const rules = (formData.conditional_expected_values || []).filter((_, i) => i !== idx);
    setFormData({ ...formData, conditional_expected_values: rules });
  };

  const addExpectedValue = () => {
    const key = newExpKey.trim();
    if (!key) return;
    const parsed = newExpVal === "true" ? true : newExpVal === "false" ? false : isNaN(newExpVal) || newExpVal === "" ? newExpVal : Number(newExpVal);
    setFormData({ ...formData, expected_values: { ...(formData.expected_values || {}), [key]: parsed } });
    setNewExpKey("");
    setNewExpVal("");
  };

  const removeExpectedValue = (key) => {
    const next = { ...(formData.expected_values || {}) };
    delete next[key];
    setFormData({ ...formData, expected_values: next });
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[600px] max-h-[90vh]" data-testid="step-form-dialog">
        <DialogHeader>
          <DialogTitle>{editingStep ? "Edit Step" : "Add New Step"}</DialogTitle>
          <DialogDescription>
            Define a verification step with reference image and criteria
          </DialogDescription>
        </DialogHeader>

        <ScrollArea className="max-h-[60vh] pr-4">
          <div className="space-y-4 py-4">
            <div className="grid grid-cols-2 gap-4">
              <div className="space-y-2">
                <Label htmlFor="step_number">Step Number</Label>
                <Input
                  id="step_number"
                  type="number"
                  min={1}
                  max={15}
                  value={formData.step_number}
                  onChange={(e) => setFormData({ ...formData, step_number: parseInt(e.target.value) })}
                  className="font-mono"
                  data-testid="step-number-input"
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="phase">Phase</Label>
                <Select
                  value={formData.phase_id}
                  onValueChange={onPhaseChange}
                >
                  <SelectTrigger id="phase" data-testid="step-phase-select">
                    <SelectValue placeholder="Select a phase" />
                  </SelectTrigger>
                  <SelectContent>
                    {phases.length > 0 ? (
                      phases.map((phase) => (
                        <SelectItem key={phase.id} value={phase.id}>
                          <div className="flex items-center gap-2">
                            <div
                              className="w-3 h-3 rounded-full"
                              style={{ backgroundColor: phase.color }}
                            />
                            {phase.name}
                          </div>
                        </SelectItem>
                      ))
                    ) : (
                      <>
                        <SelectItem value="phase_1">Phase 1: Configuration</SelectItem>
                        <SelectItem value="phase_2">Phase 2: Wiring</SelectItem>
                        <SelectItem value="phase_3">Phase 3: Functional</SelectItem>
                      </>
                    )}
                  </SelectContent>
                </Select>
              </div>
            </div>

            <div className="space-y-2">
              <Label htmlFor="name">Step Name</Label>
              <Input
                id="name"
                placeholder="e.g., App-Physical Sync"
                value={formData.name}
                onChange={(e) => setFormData({ ...formData, name: e.target.value })}
                data-testid="step-name-input"
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="description">Description</Label>
              <Textarea
                id="description"
                placeholder="Describe what this step verifies..."
                value={formData.description}
                onChange={(e) => setFormData({ ...formData, description: e.target.value })}
                rows={3}
                data-testid="step-description-input"
              />
            </div>

            <div className="space-y-2">
              <div className="flex items-center gap-2">
                <Label htmlFor="cv_task">CV/AI Task Type</Label>
                <TooltipProvider>
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <HelpCircle className="w-4 h-4 text-muted-foreground cursor-help" />
                    </TooltipTrigger>
                    <TooltipContent side="right" className="max-w-sm">
                      <p className="font-medium mb-1">AI Task Templates</p>
                      <p className="text-xs text-muted-foreground">Select the computer vision task that best matches your verification requirement. Each task uses specialized AI prompts.</p>
                    </TooltipContent>
                  </Tooltip>
                </TooltipProvider>
              </div>
              <Select
                value={formData.cv_task}
                onValueChange={(value) => setFormData({ ...formData, cv_task: value })}
              >
                <SelectTrigger id="cv_task" data-testid="step-cv-task-select">
                  <SelectValue placeholder="Select task type" />
                </SelectTrigger>
                <SelectContent>
                  {Object.entries(cvTemplates).length > 0 ? (
                    Object.entries(cvTemplates).map(([key, template]) => (
                      <SelectItem key={key} value={template.name}>
                        <div className="flex items-center gap-2">
                          <Brain className="w-3 h-3 text-blue-500" />
                          <span>{template.name}</span>
                        </div>
                      </SelectItem>
                    ))
                  ) : (
                    <>
                      <SelectItem value="Classification">Classification</SelectItem>
                      <SelectItem value="Object Detection">Object Detection</SelectItem>
                      <SelectItem value="Anomaly Detection">Anomaly Detection</SelectItem>
                      <SelectItem value="Pattern Matching">Pattern Matching</SelectItem>
                      <SelectItem value="Instance Counting">Instance Counting</SelectItem>
                      <SelectItem value="Color Segmentation">Color Segmentation</SelectItem>
                      <SelectItem value="Keypoint Detection">Keypoint Detection</SelectItem>
                      <SelectItem value="Geometric Analysis">Geometric Analysis</SelectItem>
                      <SelectItem value="Luminance Analysis">Luminance Analysis</SelectItem>
                      <SelectItem value="OCR">OCR</SelectItem>
                      <SelectItem value="Temporal Analysis">Temporal Analysis</SelectItem>
                      <SelectItem value="API Call">API Call / Port Verification</SelectItem>
                    </>
                  )}
                </SelectContent>
              </Select>

              {/* CV Template Info */}
              {formData.cv_task && cvTemplates && Object.values(cvTemplates).find(t => t.name === formData.cv_task) && (
                <div className="p-3 mt-2 bg-blue-500/10 rounded-lg border border-blue-500/20">
                  <div className="flex items-center gap-2 mb-1">
                    <Brain className="w-4 h-4 text-blue-500" />
                    <span className="text-sm font-medium text-blue-700">
                      {Object.values(cvTemplates).find(t => t.name === formData.cv_task)?.name}
                    </span>
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {Object.values(cvTemplates).find(t => t.name === formData.cv_task)?.description}
                  </p>
                  <p className="text-xs text-blue-600 mt-1">
                    <strong>Example:</strong> {Object.values(cvTemplates).find(t => t.name === formData.cv_task)?.example}
                  </p>
                </div>
              )}
            </div>

            <div className="space-y-2">
              <Label htmlFor="pass_criteria">Pass Criteria</Label>
              <Input
                id="pass_criteria"
                placeholder="e.g., Sensor count matches app selection"
                value={formData.pass_criteria}
                onChange={(e) => setFormData({ ...formData, pass_criteria: e.target.value })}
                data-testid="step-pass-criteria-input"
              />
            </div>

            {/* Expected Values */}
            <div className="space-y-2">
              <Label className="flex items-center gap-2">
                <Brain className="w-4 h-4 text-purple-500" />
                Expected Values
                <span className="text-xs text-muted-foreground font-normal">(hints passed to AI)</span>
              </Label>
              {Object.entries(formData.expected_values || {}).length > 0 && (
                <div className="flex flex-wrap gap-1 mb-2">
                  {Object.entries(formData.expected_values || {}).map(([k, v]) => (
                    <Badge key={k} variant="secondary" className="gap-1 font-mono text-xs">
                      {k}: {String(v)}
                      <button type="button" onClick={() => removeExpectedValue(k)} className="ml-1 hover:text-destructive">
                        <X className="w-3 h-3" />
                      </button>
                    </Badge>
                  ))}
                </div>
              )}
              <div className="flex gap-2">
                <Input
                  placeholder="key (e.g. sensor_present)"
                  value={newExpKey}
                  onChange={(e) => setNewExpKey(e.target.value)}
                  className="font-mono text-sm h-8"
                  onKeyDown={(e) => e.key === "Enter" && addExpectedValue()}
                />
                <Input
                  placeholder="value (true / false / number / text)"
                  value={newExpVal}
                  onChange={(e) => setNewExpVal(e.target.value)}
                  className="font-mono text-sm h-8"
                  onKeyDown={(e) => e.key === "Enter" && addExpectedValue()}
                />
                <Button type="button" size="sm" variant="outline" onClick={addExpectedValue} className="h-8 px-2">
                  <Plus className="w-4 h-4" />
                </Button>
              </div>
              <p className="text-xs text-muted-foreground">
                Use <code className="text-xs bg-muted px-1 rounded">true</code> / <code className="text-xs bg-muted px-1 rounded">false</code> for booleans, numbers for numeric checks, or text for string values.
              </p>
            </div>

            {/* Conditional Expected Values */}
            <div className="space-y-2 border-t pt-3">
              <Label className="flex items-center gap-2">
                <GitBranch className="w-4 h-4 text-orange-500" />
                Conditional Values
                <span className="text-xs text-muted-foreground font-normal">(vary expected value by test input selection)</span>
              </Label>

              {(formData.conditional_expected_values || []).map((rule, idx) => (
                <div key={idx} className="bg-muted/50 rounded-lg px-3 py-2 text-xs space-y-1">
                  <div className="flex items-center justify-between">
                    <span className="font-mono">
                      when <span className="text-blue-600 font-semibold">{rule.when_field}</span> = <span className="text-green-600 font-semibold">"{rule.when_value}"</span>
                    </span>
                    <button type="button" onClick={() => removeRule(idx)} className="hover:text-destructive">
                      <X className="w-3 h-3" />
                    </button>
                  </div>
                  {rule.pass_criteria && <p className="text-muted-foreground">→ {rule.pass_criteria}</p>}
                  {rule.expected_values && Object.keys(rule.expected_values).length > 0 && (
                    <div className="flex flex-wrap gap-1 mt-1">
                      {Object.entries(rule.expected_values).map(([k, v]) => (
                        <Badge key={k} variant="outline" className="font-mono text-xs">{k}: {String(v)}</Badge>
                      ))}
                    </div>
                  )}
                </div>
              ))}

              {showRuleForm ? (
                <div className="border rounded-lg p-3 space-y-2 bg-background">
                  <div className="grid grid-cols-2 gap-2">
                    <div className="space-y-1">
                      <Label className="text-xs">Field</Label>
                      {productInputFields.length > 0 ? (
                        <Select
                          value={newRule.when_field}
                          onValueChange={(v) => setNewRule({ ...newRule, when_field: v, when_value: "" })}
                        >
                          <SelectTrigger className="h-8 text-xs font-mono"><SelectValue placeholder="Select field…" /></SelectTrigger>
                          <SelectContent>
                            {productInputFields.map((f) => (
                              <SelectItem key={f.key} value={f.key}>
                                <span className="font-mono">{f.key}</span>
                                <span className="text-muted-foreground ml-1">({f.label})</span>
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                      ) : (
                        <p className="text-xs text-amber-600 col-span-2 bg-amber-50 border border-amber-200 rounded px-2 py-1.5">
                          No test input fields on this product. Add a <strong>Select</strong>-type field in Products → Test Input Fields first.
                        </p>
                      )}
                    </div>
                    <div className="space-y-1">
                      <Label className="text-xs">Selected Value</Label>
                      {newRule.when_field && productInputFields.find(f => f.key === newRule.when_field)?.type === "select" ? (
                        <Select
                          value={newRule.when_value}
                          onValueChange={(v) => setNewRule({ ...newRule, when_value: v })}
                        >
                          <SelectTrigger className="h-8 text-xs font-mono"><SelectValue placeholder="Select option…" /></SelectTrigger>
                          <SelectContent>
                            {(productInputFields.find(f => f.key === newRule.when_field)?.options || []).map((opt) => (
                              <SelectItem key={opt} value={opt}>{opt}</SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                      ) : newRule.when_field ? (
                        <Input
                          placeholder="e.g. 130"
                          value={newRule.when_value}
                          onChange={(e) => setNewRule({ ...newRule, when_value: e.target.value })}
                          className="h-8 text-xs font-mono"
                        />
                      ) : null}
                    </div>
                  </div>
                  <div className="space-y-1">
                    <Label className="text-xs">Pass Criteria for this condition</Label>
                    <Input
                      placeholder="e.g. Ammeter reads 0.4A ±15% for 130°C"
                      value={newRule.pass_criteria}
                      onChange={(e) => setNewRule({ ...newRule, pass_criteria: e.target.value })}
                      className="h-8 text-xs"
                    />
                  </div>
                  <div className="space-y-1">
                    <Label className="text-xs">Expected Values for this condition</Label>
                    {Object.keys(newRule.expected_values).length > 0 && (
                      <div className="flex flex-wrap gap-1 mb-1">
                        {Object.entries(newRule.expected_values).map(([k, v]) => (
                          <Badge key={k} variant="secondary" className="font-mono text-xs gap-1">
                            {k}: {String(v)}
                            <button type="button" onClick={() => {
                              const next = { ...newRule.expected_values };
                              delete next[k];
                              setNewRule({ ...newRule, expected_values: next });
                            }}><X className="w-3 h-3" /></button>
                          </Badge>
                        ))}
                      </div>
                    )}
                    <div className="flex gap-1">
                      <Input placeholder="key (e.g. ampere)" value={newRuleExpKey} onChange={(e) => setNewRuleExpKey(e.target.value)} className="font-mono text-xs h-8" onKeyDown={(e) => e.key === "Enter" && addRuleExpectedValue()} />
                      <Input placeholder="value (e.g. 0.4)" value={newRuleExpVal} onChange={(e) => setNewRuleExpVal(e.target.value)} className="font-mono text-xs h-8" onKeyDown={(e) => e.key === "Enter" && addRuleExpectedValue()} />
                      <Button type="button" size="sm" variant="outline" onClick={addRuleExpectedValue} className="h-8 px-2"><Plus className="w-3 h-3" /></Button>
                    </div>
                  </div>
                  <div className="flex gap-2">
                    <Button type="button" size="sm" onClick={commitRule} disabled={!canCommitRule}>Add Rule</Button>
                    <Button type="button" size="sm" variant="ghost" onClick={() => { setShowRuleForm(false); setNewRule({ when_field: "", when_value: "", pass_criteria: "", expected_values: {} }); }}>Cancel</Button>
                  </div>
                </div>
              ) : (
                <Button type="button" variant="outline" size="sm" onClick={() => setShowRuleForm(true)}>
                  <Plus className="w-3 h-3 mr-1" /> Add Conditional Rule
                </Button>
              )}
            </div>

            <div className="flex items-center justify-between rounded-lg border p-3">
              <div className="space-y-0.5">
                <Label className="flex items-center gap-2">
                  <ShieldAlert className="w-4 h-4 text-amber-500" />
                  Mandatory Step
                </Label>
                <p className="text-xs text-muted-foreground">
                  Test cannot be completed unless this step passes
                </p>
              </div>
              <Switch
                checked={formData.mandatory || false}
                onCheckedChange={(checked) => setFormData({ ...formData, mandatory: checked })}
              />
            </div>

            {formData.mandatory && (
              <div className="space-y-2">
                <Label htmlFor="expected_pattern">Expected Pattern (Regex)</Label>
                <Input
                  id="expected_pattern"
                  placeholder="e.g., ^AB[A-Z]{2}-?\d{2}-?\d{2}-?[A-Z]{2}$"
                  value={formData.expected_pattern || ""}
                  onChange={(e) => setFormData({ ...formData, expected_pattern: e.target.value })}
                  className="font-mono text-sm"
                />
                <p className="text-xs text-muted-foreground">
                  For OCR steps: the read value must match this regex pattern
                </p>
              </div>
            )}

            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-2">
                <Label htmlFor="report_section">Report Section</Label>
                <Input
                  id="report_section"
                  placeholder="e.g., mechanical"
                  value={formData.report_mapping?.section || ""}
                  onChange={(e) => setFormData({
                    ...formData,
                    report_mapping: e.target.value ? { ...formData.report_mapping, section: e.target.value, row_index: formData.report_mapping?.row_index ?? 0 } : null,
                  })}
                  className="font-mono text-sm"
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="report_row">Row Index</Label>
                <Input
                  id="report_row"
                  type="number"
                  min="0"
                  placeholder="0"
                  value={formData.report_mapping?.row_index ?? ""}
                  onChange={(e) => {
                    const val = e.target.value === "" ? 0 : parseInt(e.target.value, 10);
                    setFormData({
                      ...formData,
                      report_mapping: formData.report_mapping?.section ? { ...formData.report_mapping, row_index: val } : null,
                    });
                  }}
                  className="font-mono text-sm"
                />
              </div>
            </div>

            <div className="space-y-2">
              <Label>Reference Image</Label>
              <div
                className="aspect-video bg-muted rounded-lg border-2 border-dashed flex items-center justify-center cursor-pointer hover:bg-muted/80 transition-colors"
                onClick={() => fileInputRef.current?.click()}
              >
                {formData.reference_image_base64 ? (
                  <img
                    src={`data:image/jpeg;base64,${formData.reference_image_base64}`}
                    alt="Reference"
                    className="w-full h-full object-contain rounded-lg"
                  />
                ) : (
                  <div className="text-center text-muted-foreground">
                    <Upload className="w-8 h-8 mx-auto mb-2 opacity-50" />
                    <p className="text-sm">Click to upload reference image</p>
                  </div>
                )}
              </div>
              <input
                ref={fileInputRef}
                type="file"
                accept="image/jpeg,image/png,image/webp"
                className="hidden"
                onChange={onImageUpload}
                data-testid="step-image-upload"
              />
              {formData.reference_image_base64 && (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => setFormData({ ...formData, reference_image_base64: null })}
                >
                  Remove image
                </Button>
              )}
            </div>
          </div>
        </ScrollArea>

        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button onClick={onSubmit} disabled={submitting} data-testid="save-step-btn">
            {submitting && <Loader2 className="w-4 h-4 mr-2 animate-spin" />}
            {editingStep ? "Update" : "Create"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};
