import { useState, useEffect, useCallback, useMemo } from "react";
import axios from "axios";
import { useAuth, API } from "../App";
import { toast } from "sonner";
import { Card, CardContent } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { Textarea } from "../components/ui/textarea";
import { Badge } from "../components/ui/badge";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../components/ui/select";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "../components/ui/dialog";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "../components/ui/table";
import { 
  Plus, 
  Pencil, 
  Trash2, 
  Package,
  Droplets,
  Flame,
  Gauge,
  Thermometer,
  Zap,
  Wind,
  Layers,
  Hash,
  Loader2
} from "lucide-react";

const ICON_MAP = {
  droplets: Droplets,
  flame: Flame,
  gauge: Gauge,
  thermometer: Thermometer,
  zap: Zap,
  wind: Wind,
};

export default function ProductsPage() {
  const { token } = useAuth();
  const [products, setProducts] = useState([]);
  const [productTypes, setProductTypes] = useState([]);
  const [loading, setLoading] = useState(true);
  const [showDialog, setShowDialog] = useState(false);
  const [editingProduct, setEditingProduct] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  
  const defaultTolerance = {
    defect_sensitivity: "normal",
    ocr_match_mode: "format_only",
    assembly_check: "strict",
    flow_threshold_lph: 20,
    ma_tolerance: 0.1,
    calibration_tolerance_percent: 5,
    custom_rules: ""
  };

  const [formData, setFormData] = useState({
    name: "",
    description: "",
    product_type_id: "",
    sensor_options: [1, 2, 3],
    power_options: ["24W DC", "230W AC"],
    tolerance_config: { ...defaultTolerance }
  });

  const headers = useMemo(() => ({ Authorization: `Bearer ${token}` }), [token]);

  const fetchData = useCallback(async () => {
    try {
      const [productsRes, typesRes] = await Promise.all([
        axios.get(`${API}/products`, { headers }),
        axios.get(`${API}/product-types`, { headers })
      ]);
      setProducts(productsRes.data);
      setProductTypes(typesRes.data);
      
      // Set default product type
      if (typesRes.data.length > 0) {
        setFormData(prev => prev.product_type_id ? prev : { ...prev, product_type_id: typesRes.data[0].id });
      }
    } catch (error) {
      toast.error("Failed to load data");
    } finally {
      setLoading(false);
    }
  }, [headers]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  const handleOpenDialog = (product = null) => {
    if (product) {
      setEditingProduct(product);
      setFormData({
        name: product.name,
        description: product.description,
        product_type_id: product.product_type_id || "",
        sensor_options: product.sensor_options,
        power_options: product.power_options,
        tolerance_config: product.tolerance_config || { ...defaultTolerance }
      });
    } else {
      setEditingProduct(null);
      const defaultType = productTypes[0];
      setFormData({
        name: "",
        description: "",
        product_type_id: defaultType?.id || "",
        sensor_options: defaultType?.default_sensor_options || [1, 2, 3],
        power_options: defaultType?.default_power_options || ["24W DC", "230W AC"],
        tolerance_config: { ...defaultTolerance }
      });
    }
    setShowDialog(true);
  };

  const handleProductTypeChange = (typeId) => {
    const selectedType = productTypes.find(t => t.id === typeId);
    if (selectedType && !editingProduct) {
      setFormData({
        ...formData,
        product_type_id: typeId,
        sensor_options: selectedType.default_sensor_options,
        power_options: selectedType.default_power_options
      });
    } else {
      setFormData({ ...formData, product_type_id: typeId });
    }
  };

  const handleSubmit = async () => {
    if (!formData.name.trim()) {
      toast.error("Product name is required");
      return;
    }
    if (!formData.product_type_id) {
      toast.error("Please select a product type");
      return;
    }

    setSubmitting(true);
    try {
      if (editingProduct) {
        await axios.put(`${API}/products/${editingProduct.id}`, formData, { headers });
        toast.success("Product updated");
      } else {
        await axios.post(`${API}/products`, formData, { headers });
        toast.success("Product created");
      }
      setShowDialog(false);
      fetchData();
    } catch (error) {
      toast.error(error.response?.data?.detail || "Operation failed");
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async (id) => {
    if (!window.confirm("Are you sure? This will also delete all verification steps.")) return;
    
    try {
      await axios.delete(`${API}/products/${id}`, { headers });
      toast.success("Product deleted");
      fetchData();
    } catch (error) {
      toast.error("Failed to delete product");
    }
  };

  const toggleSensorOption = (sensor) => {
    const current = formData.sensor_options;
    if (current.includes(sensor)) {
      if (current.length > 1) {
        setFormData({ ...formData, sensor_options: current.filter(s => s !== sensor) });
      }
    } else {
      setFormData({ ...formData, sensor_options: [...current, sensor].sort((a, b) => a - b) });
    }
  };

  const togglePowerOption = (power) => {
    const current = formData.power_options;
    if (current.includes(power)) {
      if (current.length > 1) {
        setFormData({ ...formData, power_options: current.filter(p => p !== power) });
      }
    } else {
      setFormData({ ...formData, power_options: [...current, power] });
    }
  };

  const getIconForType = (product) => {
    const type = productTypes.find(t => t.id === product.product_type_id);
    const iconName = type?.icon || "droplets";
    return ICON_MAP[iconName] || Layers;
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-[400px]">
        <div className="animate-spin w-8 h-8 border-4 border-primary border-t-transparent rounded-full" />
      </div>
    );
  }

  const selectedType = productTypes.find(t => t.id === formData.product_type_id);

  return (
    <div className="space-y-6" data-testid="products-page">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-2xl font-bold tracking-tight">Products</h2>
          <p className="text-muted-foreground">Manage products for verification</p>
        </div>
        
        <Dialog open={showDialog} onOpenChange={setShowDialog}>
          <DialogTrigger asChild>
            <Button onClick={() => handleOpenDialog()} disabled={productTypes.length === 0} data-testid="add-product-btn">
              <Plus className="w-4 h-4 mr-2" />
              Add Product
            </Button>
          </DialogTrigger>
          <DialogContent className="sm:max-w-[500px] max-h-[90vh] overflow-y-auto">
            <DialogHeader>
              <DialogTitle>{editingProduct ? "Edit Product" : "Add New Product"}</DialogTitle>
              <DialogDescription>
                Define a product and its configuration options
              </DialogDescription>
            </DialogHeader>
            
            <div className="space-y-4 py-4">
              <div className="space-y-2">
                <Label htmlFor="product-type">Product Type</Label>
                <Select
                  value={formData.product_type_id}
                  onValueChange={handleProductTypeChange}
                >
                  <SelectTrigger id="product-type" data-testid="product-type-select">
                    <SelectValue placeholder="Select product type" />
                  </SelectTrigger>
                  <SelectContent>
                    {productTypes.map((type) => {
                      const IconComp = ICON_MAP[type.icon] || Layers;
                      return (
                        <SelectItem key={type.id} value={type.id}>
                          <div className="flex items-center gap-2">
                            <IconComp className="w-4 h-4" />
                            {type.name}
                          </div>
                        </SelectItem>
                      );
                    })}
                  </SelectContent>
                </Select>
                {productTypes.length === 0 && (
                  <p className="text-xs text-amber-600">No product types defined. Please add product types first.</p>
                )}
              </div>

              <div className="space-y-2">
                <Label htmlFor="name">Product Name</Label>
                <Input
                  id="name"
                  placeholder="e.g., Water Quality Analyzer WQA-3000"
                  value={formData.name}
                  onChange={(e) => setFormData({ ...formData, name: e.target.value })}
                  data-testid="product-name-input"
                />
              </div>

              <div className="space-y-2">
                <Label htmlFor="description">Description</Label>
                <Textarea
                  id="description"
                  placeholder="Describe the product..."
                  value={formData.description}
                  onChange={(e) => setFormData({ ...formData, description: e.target.value })}
                  rows={3}
                  data-testid="product-description-input"
                />
              </div>

              {selectedType && (
                <>
                  <div className="space-y-2">
                    <Label>Sensor Options</Label>
                    <div className="flex gap-2 flex-wrap">
                      {selectedType.default_sensor_options.map((sensor) => (
                        <Button
                          key={sensor}
                          type="button"
                          variant={formData.sensor_options.includes(sensor) ? "default" : "outline"}
                          size="sm"
                          onClick={() => toggleSensorOption(sensor)}
                          data-testid={`sensor-option-${sensor}`}
                        >
                          <Hash className="w-4 h-4 mr-1" />
                          {sensor}
                        </Button>
                      ))}
                    </div>
                  </div>

                  <div className="space-y-2">
                    <Label>Power Options</Label>
                    <div className="flex gap-2 flex-wrap">
                      {selectedType.default_power_options.map((power) => (
                        <Button
                          key={power}
                          type="button"
                          variant={formData.power_options.includes(power) ? "default" : "outline"}
                          size="sm"
                          onClick={() => togglePowerOption(power)}
                          data-testid={`power-option-${power.replace(/\s+/g, '-')}`}
                        >
                          <Zap className="w-4 h-4 mr-1" />
                          {power}
                        </Button>
                      ))}
                    </div>
                  </div>
                </>
              )}
            </div>

            {/* Tolerance Configuration */}
            <div className="space-y-3 border-t pt-4">
              <Label className="text-sm font-semibold">AI Tolerance Configuration</Label>
              <div className="grid grid-cols-2 gap-3">
                <div className="space-y-1">
                  <Label className="text-xs">Defect Sensitivity</Label>
                  <Select value={formData.tolerance_config?.defect_sensitivity || "normal"} onValueChange={(v) => setFormData({...formData, tolerance_config: {...formData.tolerance_config, defect_sensitivity: v}})}>
                    <SelectTrigger className="h-8 text-xs"><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="lenient">Lenient (major defects only)</SelectItem>
                      <SelectItem value="normal">Normal (ignore dust)</SelectItem>
                      <SelectItem value="strict">Strict (flag everything)</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
                <div className="space-y-1">
                  <Label className="text-xs">OCR Match Mode</Label>
                  <Select value={formData.tolerance_config?.ocr_match_mode || "format_only"} onValueChange={(v) => setFormData({...formData, tolerance_config: {...formData.tolerance_config, ocr_match_mode: v}})}>
                    <SelectTrigger className="h-8 text-xs"><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="presence">Presence (text exists)</SelectItem>
                      <SelectItem value="format_only">Format (readable & correct format)</SelectItem>
                      <SelectItem value="exact">Exact (must match precisely)</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
                <div className="space-y-1">
                  <Label className="text-xs">Assembly Check</Label>
                  <Select value={formData.tolerance_config?.assembly_check || "strict"} onValueChange={(v) => setFormData({...formData, tolerance_config: {...formData.tolerance_config, assembly_check: v}})}>
                    <SelectTrigger className="h-8 text-xs"><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="visual">Visual (component visible)</SelectItem>
                      <SelectItem value="strict">Strict (must be installed in position)</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
                <div className="space-y-1">
                  <Label className="text-xs">Min Flow (LPH)</Label>
                  <Input type="number" className="h-8 text-xs" value={formData.tolerance_config?.flow_threshold_lph || 20} onChange={(e) => setFormData({...formData, tolerance_config: {...formData.tolerance_config, flow_threshold_lph: Number(e.target.value)}})} />
                </div>
                <div className="space-y-1">
                  <Label className="text-xs">4-20mA Tolerance (mA)</Label>
                  <Input type="number" step="0.01" className="h-8 text-xs" value={formData.tolerance_config?.ma_tolerance || 0.1} onChange={(e) => setFormData({...formData, tolerance_config: {...formData.tolerance_config, ma_tolerance: Number(e.target.value)}})} />
                </div>
                <div className="space-y-1">
                  <Label className="text-xs">Calibration Tolerance (%)</Label>
                  <Input type="number" className="h-8 text-xs" value={formData.tolerance_config?.calibration_tolerance_percent || 5} onChange={(e) => setFormData({...formData, tolerance_config: {...formData.tolerance_config, calibration_tolerance_percent: Number(e.target.value)}})} />
                </div>
              </div>
              <div className="space-y-1">
                <Label className="text-xs">Custom Rules</Label>
                <Textarea className="text-xs resize-none" rows={2} placeholder="e.g., For single-channel units, only verify chlorine..." value={formData.tolerance_config?.custom_rules || ""} onChange={(e) => setFormData({...formData, tolerance_config: {...formData.tolerance_config, custom_rules: e.target.value}})} />
              </div>
            </div>

            <DialogFooter>
              <Button variant="outline" onClick={() => setShowDialog(false)}>Cancel</Button>
              <Button onClick={handleSubmit} disabled={submitting} data-testid="save-product-btn">
                {submitting ? (
                  <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                ) : null}
                {editingProduct ? "Update" : "Create"}
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </div>

      {/* Products Table */}
      <Card>
        <CardContent className="p-0">
          {products.length === 0 ? (
            <div className="text-center py-12">
              <Package className="w-12 h-12 mx-auto mb-4 text-muted-foreground opacity-50" />
              <p className="text-muted-foreground">No products yet</p>
              <p className="text-sm text-muted-foreground">Add your first product to get started</p>
            </div>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Product</TableHead>
                  <TableHead>Type</TableHead>
                  <TableHead>Sensors</TableHead>
                  <TableHead>Power Options</TableHead>
                  <TableHead>Created</TableHead>
                  <TableHead className="text-right">Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {products.map((product) => {
                  const IconComp = getIconForType(product);
                  return (
                    <TableRow key={product.id} data-testid={`product-row-${product.id}`}>
                      <TableCell>
                        <div>
                          <p className="font-medium">{product.name}</p>
                          <p className="text-sm text-muted-foreground truncate max-w-[300px]">
                            {product.description}
                          </p>
                        </div>
                      </TableCell>
                      <TableCell>
                        <Badge variant="outline" className="gap-1">
                          <IconComp className="w-3 h-3" />
                          {product.product_type_name || product.product_type?.replace("_", " ")}
                        </Badge>
                      </TableCell>
                      <TableCell>
                        <div className="flex gap-1">
                          {product.sensor_options.map((s) => (
                            <Badge key={s} variant="secondary" className="font-mono">
                              {s}
                            </Badge>
                          ))}
                        </div>
                      </TableCell>
                      <TableCell>
                        <div className="flex gap-1 flex-wrap">
                          {product.power_options.map((p) => (
                            <Badge key={p} variant="secondary" className="text-xs">
                              {p}
                            </Badge>
                          ))}
                        </div>
                      </TableCell>
                      <TableCell className="text-muted-foreground text-sm">
                        {new Date(product.created_at).toLocaleDateString()}
                      </TableCell>
                      <TableCell className="text-right">
                        <div className="flex justify-end gap-2">
                          <Button
                            variant="ghost"
                            size="icon"
                            onClick={() => handleOpenDialog(product)}
                            data-testid={`edit-product-${product.id}`}
                          >
                            <Pencil className="w-4 h-4" />
                          </Button>
                          <Button
                            variant="ghost"
                            size="icon"
                            className="text-destructive hover:text-destructive"
                            onClick={() => handleDelete(product.id)}
                            data-testid={`delete-product-${product.id}`}
                          >
                            <Trash2 className="w-4 h-4" />
                          </Button>
                        </div>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
