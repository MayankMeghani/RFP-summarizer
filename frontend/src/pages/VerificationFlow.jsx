import { useState, useEffect, useRef, useCallback, useMemo } from "react";
import { useParams, useNavigate } from "react-router-dom";
import axios from "axios";
import { useAuth, API } from "../App";
import { toast } from "sonner";
import { Card, CardContent } from "../components/ui/card";
import { Progress } from "../components/ui/progress";
import { compressImage, compressFromCanvas } from "../utils/imageCompression";
import { checkImageQuality } from "../utils/imageQuality";
import { useCompressionSettings } from "../utils/CompressionContext";
import { ImageCropper } from "../components/ImageCropper";
import { VerificationHeader } from "../components/verification/VerificationHeader";
import { StepsList } from "../components/verification/StepsList";
import { StepVerificationPanel } from "../components/verification/StepVerificationPanel";

// Merge incoming session data with existing state, preserving captured_image_base64
// that the backend strips from responses to keep payloads small.
const mergeTestImages = (newData, prevTest) => {
  if (!newData?.step_results || !prevTest?.step_results) return newData;
  return {
    ...newData,
    step_results: newData.step_results.map(sr => {
      const prev = prevTest.step_results.find(e => e.step_id === sr.step_id);
      return { ...sr, captured_image_base64: sr.captured_image_base64 ?? prev?.captured_image_base64 };
    }),
  };
};

export default function VerificationFlow() {
  const { testId } = useParams();
  const { token } = useAuth();
  const compressionSettings = useCompressionSettings();
  const navigate = useNavigate();
  const fileInputRef = useRef(null);
  const videoRef = useRef(null);
  const pollIntervalRef = useRef(null);
  const pollTimeoutRef = useRef(null);
  const canvasRef = useRef(null);

  const [test, setTest] = useState(null);
  const [steps, setSteps] = useState([]);
  const [loading, setLoading] = useState(true);
  const [verifying, setVerifying] = useState(false);
  const [selectedImage, setSelectedImage] = useState(null);
  const [notes, setNotes] = useState("");
  const [activeStep, setActiveStep] = useState(0);
  const [cameraActive, setCameraActive] = useState(false);
  const [cameraError, setCameraError] = useState(null);
  const [downloadingPdf, setDownloadingPdf] = useState(null);
  const [imageQuality, setImageQuality] = useState(null);
  const [showCropper, setShowCropper] = useState(false);

  const headers = useMemo(() => ({ Authorization: `Bearer ${token}` }), [token]);

  useEffect(() => {
    const loadTestData = async () => {
      try {
        const testRes = await axios.get(`${API}/tests/${testId}`, { headers });
        setTest(testRes.data);

        const productSteps = await axios.get(`${API}/steps?product_id=${testRes.data.product_id}`, { headers });
        setSteps(productSteps.data);

        const currentStepIndex = testRes.data.step_results.findIndex(
          sr => sr.status === "pending"
        );
        setActiveStep(currentStepIndex >= 0 ? currentStepIndex : testRes.data.step_results.length - 1);
      } catch (error) {
        toast.error("Failed to load test data");
      } finally {
        setLoading(false);
      }
    };
    loadTestData();
  }, [testId, headers]);

  useEffect(() => {
    const currentVideo = videoRef.current;
    return () => {
      if (currentVideo && currentVideo.srcObject) {
        currentVideo.srcObject.getTracks().forEach(track => track.stop());
      }
    };
  }, []);

  useEffect(() => {
    return () => {
      if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);
      if (pollTimeoutRef.current) clearTimeout(pollTimeoutRef.current);
    };
  }, []);

  const startCamera = async () => {
    try {
      setCameraError(null);
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment", width: { ideal: 1280 }, height: { ideal: 720 } }
      });
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        setCameraActive(true);
      }
    } catch (error) {
      console.error("Camera error:", error);
      setCameraError("Could not access camera. Please check permissions.");
      toast.error("Camera access denied or not available");
    }
  };

  const stopCamera = () => {
    if (videoRef.current && videoRef.current.srcObject) {
      videoRef.current.srcObject.getTracks().forEach(track => track.stop());
      videoRef.current.srcObject = null;
    }
    setCameraActive(false);
  };

  const capturePhoto = useCallback(() => {
    if (!videoRef.current || !canvasRef.current) return;
    const video = videoRef.current;
    const compressedBase64 = compressFromCanvas(video, {
      maxWidth: compressionSettings.maxWidth,
      maxHeight: compressionSettings.maxHeight,
      quality: compressionSettings.quality
    });
    setSelectedImage(compressedBase64);
    setImageQuality(null);
    stopCamera();
    checkImageQuality(compressedBase64).then((q) => {
      setImageQuality(q);
      if (q.quality === "poor") {
        toast.warning(`Image quality issue: ${q.suggestions}`, { duration: 6000 });
      } else if (q.quality === "fair") {
        toast.info(`Tip: ${q.suggestions}`, { duration: 4000 });
      }
    });
    toast.success("Photo captured!");
  }, [compressionSettings]);

  const handleImageUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (!file.type.startsWith("image/")) { toast.error("Please upload an image file"); return; }
    try {
      toast.loading("Compressing image...", { id: "compress" });
      const compressedBase64 = await compressImage(file, {
        maxWidth: compressionSettings.maxWidth,
        maxHeight: compressionSettings.maxHeight,
        quality: compressionSettings.quality,
        maxSizeKB: compressionSettings.maxSizeKB
      });
      setSelectedImage(compressedBase64);
      setImageQuality(null);
      checkImageQuality(compressedBase64).then((q) => {
        setImageQuality(q);
        if (q.quality === "poor") {
          toast.warning(`Image quality issue: ${q.suggestions}`, { id: "compress", duration: 6000 });
        } else if (q.quality === "fair") {
          toast.info(`Tip: ${q.suggestions}`, { id: "compress", duration: 4000 });
        } else {
          toast.success("Image ready!", { id: "compress" });
        }
      });
    } catch (error) {
      toast.error("Failed to process image", { id: "compress" });
      console.error("Image compression error:", error);
    }
  };

  const handleVerifyStep = async () => {
    if (!selectedImage) { toast.error("Please capture or upload an image"); return; }
    const currentStepResult = test.step_results[activeStep];
    if (!currentStepResult) return;

    setVerifying(true);
    try {
      // Submit image — returns immediately with "analyzing" status
      const response = await axios.post(
        `${API}/tests/${testId}/verify-step`,
        { step_id: currentStepResult.step_id, captured_image_base64: selectedImage, notes: notes },
        { headers }
      );

      setTest(prev => mergeTestImages(response.data, prev));
      setSelectedImage(null);
      setNotes("");
      setImageQuality(null);
      setVerifying(false);

      // Auto-advance to next step so engineer can work in parallel
      if (activeStep < response.data.step_results.length - 1) {
        setActiveStep(activeStep + 1);
        toast.success("Image submitted! AI analyzing in background — you can start the next step now.", { duration: 4000 });
      } else {
        toast.info("Image submitted — AI analyzing last step...");
      }

      // Poll for AI result in background (non-blocking)
      const stepId = currentStepResult.step_id;
      let errorCount = 0;

      if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);
      if (pollTimeoutRef.current) clearTimeout(pollTimeoutRef.current);

      pollIntervalRef.current = setInterval(async () => {
        try {
          const pollRes = await axios.get(
            `${API}/tests/${testId}/step-status/${stepId}`,
            { headers }
          );
          errorCount = 0;
          if (pollRes.data.status !== "analyzing") {
            clearInterval(pollIntervalRef.current);
            clearTimeout(pollTimeoutRef.current);
            pollIntervalRef.current = null;
            pollTimeoutRef.current = null;
            const updatedTest = pollRes.data.test;
            if (updatedTest) setTest(prev => mergeTestImages(updatedTest, prev));
            // Show result as a toast — don't block or jump steps
            const stepName = updatedTest?.step_results?.find(s => s.step_id === stepId)?.step_name || "Step";
            if (pollRes.data.status === "pass") { toast.success(`${stepName}: Passed`, { duration: 3000 }); }
            else if (pollRes.data.status === "fail") { toast.error(`${stepName}: Failed — check results`, { duration: 5000 }); }
            else if (pollRes.data.ai_analysis?.error_type) { toast.error(`${stepName}: AI error — see details below`, { duration: 6000 }); }
            else { toast.info(`${stepName}: Warning — review needed`, { duration: 4000 }); }
            if (updatedTest && updatedTest.status !== "in_progress") {
              if (updatedTest.status === "passed") { toast.success("Test passed!"); }
              else { toast.error("Test failed — review results"); }
            }
          }
        } catch {
          errorCount++;
          if (errorCount >= 5) {
            clearInterval(pollIntervalRef.current);
            clearTimeout(pollTimeoutRef.current);
            pollIntervalRef.current = null;
            pollTimeoutRef.current = null;
            toast.error("Lost connection while waiting for AI analysis");
          }
        }
      }, 2000);

      // Safety timeout — stop polling after 2 minutes
      pollTimeoutRef.current = setTimeout(() => {
        if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);
        pollIntervalRef.current = null;
        pollTimeoutRef.current = null;
        toast.warning("AI analysis is taking longer than expected. Check back shortly.");
      }, 120000);

    } catch (error) {
      toast.error("Failed to submit image");
      setVerifying(false);
    }
  };

  const handleManualOverride = async (action, comments) => {
    const currentStepResult = test.step_results[activeStep];
    try {
      const response = await axios.post(
        `${API}/tests/${testId}/manual-override`,
        { step_id: currentStepResult.step_id, action, comments },
        { headers }
      );
      setTest(prev => mergeTestImages(response.data, prev));
      toast.success(`Step manually ${action}ed`);
    } catch (error) {
      toast.error("Failed to apply manual override");
    }
  };

  const handleSkipStep = async (reason) => {
    const currentStepResult = test.step_results[activeStep];
    try {
      const response = await axios.post(
        `${API}/tests/${testId}/skip-step`,
        { step_id: currentStepResult.step_id, reason },
        { headers }
      );
      setTest(prev => mergeTestImages(response.data, prev));
      toast.success("Step skipped");
      if (activeStep < test.step_results.length - 1) {
        setActiveStep(activeStep + 1);
      }
    } catch (error) {
      toast.error("Failed to skip step");
    }
  };

  const handleReAnalyze = async () => {
    const currentStepResult = test.step_results[activeStep];
    if (!currentStepResult) return;

    setVerifying(true);
    try {
      const response = await axios.post(
        `${API}/tests/${testId}/re-analyze`,
        { step_id: currentStepResult.step_id },
        { headers }
      );
      setTest(prev => mergeTestImages(response.data, prev));
      toast.info("Re-analyzing with updated AI settings...");

      // Poll for result
      const stepId = currentStepResult.step_id;
      let errorCount = 0;
      if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);
      if (pollTimeoutRef.current) clearTimeout(pollTimeoutRef.current);

      pollIntervalRef.current = setInterval(async () => {
        try {
          const pollRes = await axios.get(`${API}/tests/${testId}/step-status/${stepId}`, { headers });
          errorCount = 0;
          if (pollRes.data.status !== "analyzing") {
            clearInterval(pollIntervalRef.current);
            clearTimeout(pollTimeoutRef.current);
            pollIntervalRef.current = null;
            pollTimeoutRef.current = null;
            const updatedTest = pollRes.data.test;
            if (updatedTest) setTest(prev => mergeTestImages(updatedTest, prev));
            setVerifying(false);
            const stepName = updatedTest?.step_results?.find(s => s.step_id === stepId)?.step_name || "Step";
            if (pollRes.data.status === "pass") toast.success(`${stepName}: Passed (re-analysis)`);
            else if (pollRes.data.status === "fail") toast.error(`${stepName}: Failed (re-analysis)`);
            else if (pollRes.data.ai_analysis?.error_type) toast.error(`${stepName}: AI error — see details below`, { duration: 6000 });
            else toast.info(`${stepName}: Warning (re-analysis)`);
          }
        } catch {
          errorCount++;
          if (errorCount >= 5) {
            clearInterval(pollIntervalRef.current);
            pollIntervalRef.current = null;
            setVerifying(false);
            toast.error("Lost connection during re-analysis");
          }
        }
      }, 2000);

      pollTimeoutRef.current = setTimeout(() => {
        if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);
        pollIntervalRef.current = null;
        setVerifying(false);
        toast.warning("Re-analysis taking longer than expected");
      }, 120000);
    } catch (error) {
      toast.error(error.response?.data?.detail || "Failed to re-analyze");
      setVerifying(false);
    }
  };

  const handleCompleteTest = async () => {
    try {
      const response = await axios.post(`${API}/tests/${testId}/complete`, {}, { headers: { Authorization: `Bearer ${token}` } });
      setTest(prev => mergeTestImages(response.data, prev));
      toast.success(`Test ${response.data.status}!`);
    } catch (error) {
      toast.error("Failed to complete test");
    }
  };

  const handleDownloadPdf = async (includeImages = true) => {
    setDownloadingPdf(includeImages ? 'full' : 'summary');
    try {
      const response = await axios.get(`${API}/tests/${testId}/report/pdf?include_images=${includeImages}`, {
        headers,
        responseType: 'blob'
      });

      const suffix = includeImages ? '_full' : '_summary';
      const url = window.URL.createObjectURL(new Blob([response.data]));
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', `verification_report_${test.serial_number || testId}${suffix}.pdf`);
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);

      toast.success("PDF report downloaded!");
    } catch (error) {
      toast.error("Failed to download PDF report");
    } finally {
      setDownloadingPdf(null);
    }
  };

  const getPhaseLabel = (phase, phaseName) => {
    if (phaseName) return phaseName;
    switch (phase) {
      case "phase_1": return "Configuration & Physical Setup";
      case "phase_2": return "Precision Wiring";
      case "phase_3": return "Functional, Display & Data Sync";
      default: return phase;
    }
  };

  const getPhaseColor = (phase, phaseColor) => {
    if (phaseColor) return phaseColor;
    switch (phase) {
      case "phase_1": return "#3b82f6";
      case "phase_2": return "#f59e0b";
      case "phase_3": return "#10b981";
      default: return "#64748b";
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-[400px]">
        <div className="animate-spin w-8 h-8 border-4 border-primary border-t-transparent rounded-full" />
      </div>
    );
  }

  if (!test) {
    return (
      <div className="text-center py-12">
        <p className="text-muted-foreground">Test session not found</p>
        <button className="mt-4 underline" onClick={() => navigate(-1)}>Go Back</button>
      </div>
    );
  }

  const currentStepResult = test.step_results[activeStep] ?? null;
  const currentStep = steps.find(s => s.id === currentStepResult?.step_id) ?? null;
  const completedCount = test.step_results.filter(sr => ["pass", "fail", "warning", "skipped"].includes(sr.status)).length;
  const passedCount = test.step_results.filter(sr => sr.status === "pass" || sr.status === "skipped").length;
  const progress = test.total_steps > 0 ? (completedCount / test.total_steps) * 100 : 0;

  if (test.step_results.length === 0) {
    return (
      <div className="space-y-6">
        <VerificationHeader
          test={test}
          completedCount={0}
          downloadingPdf={downloadingPdf}
          onBack={() => navigate(-1)}
          onDownloadPdf={handleDownloadPdf}
          onCompleteTest={handleCompleteTest}
        />
        <div className="text-center py-16 text-muted-foreground">
          <p className="text-lg font-medium">No verification steps configured</p>
          <p className="text-sm mt-1">Add steps to this product before starting a test session.</p>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6" data-testid="verification-flow">
      <canvas ref={canvasRef} className="hidden" />

      <VerificationHeader
        test={test}
        completedCount={completedCount}
        downloadingPdf={downloadingPdf}
        onBack={() => navigate(-1)}
        onDownloadPdf={handleDownloadPdf}
        onCompleteTest={handleCompleteTest}
      />

      <Card>
        <CardContent className="pt-6">
          <div className="flex items-center justify-between mb-2">
            <span className="text-sm font-medium">Verification Progress</span>
            <span className="text-sm font-mono text-muted-foreground">{completedCount}/{test.total_steps} steps</span>
          </div>
          <Progress value={progress} className="h-2" />
          <div className="flex justify-between mt-2 text-xs text-muted-foreground">
            <span className="text-emerald-600">{passedCount} passed</span>
            <span className="text-red-600">{completedCount - passedCount} failed/warning</span>
          </div>
        </CardContent>
      </Card>

      <div className="grid gap-6 lg:grid-cols-3">
        <StepsList
          stepResults={test.step_results}
          steps={steps}
          activeStep={activeStep}
          onSelectStep={setActiveStep}
        />

        <StepVerificationPanel
          test={test}
          currentStepResult={currentStepResult}
          currentStep={currentStep}
          activeStep={activeStep}
          selectedImage={selectedImage}
          setSelectedImage={(img) => { setSelectedImage(img); if (!img) setImageQuality(null); }}
          imageQuality={imageQuality}
          notes={notes}
          setNotes={setNotes}
          verifying={verifying}
          cameraActive={cameraActive}
          cameraError={cameraError}
          videoRef={videoRef}
          fileInputRef={fileInputRef}
          getPhaseLabel={getPhaseLabel}
          getPhaseColor={getPhaseColor}
          onStartCamera={startCamera}
          onStopCamera={stopCamera}
          onCapturePhoto={capturePhoto}
          onImageUpload={handleImageUpload}
          onVerifyStep={handleVerifyStep}
          onManualOverride={handleManualOverride}
          onSkipStep={handleSkipStep}
          onCropImage={() => setShowCropper(true)}
          onReAnalyze={handleReAnalyze}
          onPrevStep={() => setActiveStep(Math.max(0, activeStep - 1))}
          onNextStep={() => setActiveStep(Math.min(test.step_results.length - 1, activeStep + 1))}
          totalSteps={test.total_steps}
          totalStepResults={test.step_results.length}
        />

        <ImageCropper
          imageBase64={selectedImage}
          open={showCropper && !!selectedImage}
          onCrop={(cropped) => {
            setSelectedImage(cropped);
            setShowCropper(false);
            setImageQuality(null);
            checkImageQuality(cropped).then(setImageQuality);
            toast.success("Image cropped!");
          }}
          onCancel={() => setShowCropper(false)}
        />
      </div>
    </div>
  );
}
