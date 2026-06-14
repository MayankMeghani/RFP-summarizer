/**
 * Image Compression Utility for AxisIndia VerifyPro
 * Compresses images before upload to prevent timeouts while maintaining quality
 */

// Named constants for default compression values
const IMAGE_MAX_WIDTH = 1920;
const IMAGE_MAX_HEIGHT = 1080;
const DEFAULT_QUALITY = 0.85;
const DEFAULT_MAX_SIZE_KB = 500;
const KB_DIVISOR = 1024;

/**
 * Compress an image file to reduce size while maintaining quality
 * @param {File} file - The image file to compress
 * @param {Object} options - Compression options
 * @param {number} options.maxWidth - Maximum width (default: IMAGE_MAX_WIDTH)
 * @param {number} options.maxHeight - Maximum height (default: IMAGE_MAX_HEIGHT)
 * @param {number} options.quality - JPEG quality 0-1 (default: DEFAULT_QUALITY)
 * @param {number} options.maxSizeKB - Target max size in KB (default: DEFAULT_MAX_SIZE_KB)
 * @returns {Promise<string>} - Base64 encoded compressed image (without data URL prefix)
 */
export const compressImage = (file, options = {}) => {
  const {
    maxWidth = IMAGE_MAX_WIDTH,
    maxHeight = IMAGE_MAX_HEIGHT,
    quality = DEFAULT_QUALITY,
    maxSizeKB = DEFAULT_MAX_SIZE_KB
  } = options;

  return new Promise((resolve, reject) => {
    // Validate file type
    if (!file.type.startsWith('image/')) {
      reject(new Error('File is not an image'));
      return;
    }

    const reader = new FileReader();
    reader.onerror = () => reject(new Error('Failed to read file'));
    
    reader.onload = (e) => {
      const img = new Image();
      img.onerror = () => reject(new Error('Failed to load image'));
      
      img.onload = () => {
        // Calculate new dimensions while maintaining aspect ratio
        let { width, height } = img;
        
        if (width > maxWidth) {
          height = (height * maxWidth) / width;
          width = maxWidth;
        }
        
        if (height > maxHeight) {
          width = (width * maxHeight) / height;
          height = maxHeight;
        }

        // Create canvas for compression
        const canvas = document.createElement('canvas');
        canvas.width = width;
        canvas.height = height;
        
        const ctx = canvas.getContext('2d');
        
        // Use better image smoothing
        ctx.imageSmoothingEnabled = true;
        ctx.imageSmoothingQuality = 'high';
        
        // Draw image on canvas
        ctx.drawImage(img, 0, 0, width, height);

        // Compress with iterative quality reduction if needed
        let currentQuality = quality;
        let base64 = canvas.toDataURL('image/jpeg', currentQuality);
        
        // Check size and reduce quality if necessary
        const maxSizeBytes = maxSizeKB * KB_DIVISOR;
        let attempts = 0;
        const maxAttempts = 5;
        
        while (base64.length * 0.75 > maxSizeBytes && currentQuality > 0.3 && attempts < maxAttempts) {
          currentQuality -= 0.1;
          base64 = canvas.toDataURL('image/jpeg', currentQuality);
          attempts++;
        }

        // Extract base64 data (remove "data:image/jpeg;base64," prefix)
        const base64Data = base64.split(',')[1];
        
        resolve(base64Data);
      };
      
      img.src = e.target.result;
    };
    
    reader.readAsDataURL(file);
  });
};

/**
 * Compress image from base64 string
 * @param {string} base64 - Base64 encoded image (with or without data URL prefix)
 * @param {Object} options - Compression options
 * @returns {Promise<string>} - Compressed base64 image
 */
export const compressBase64Image = (base64, options = {}) => {
  const {
    maxWidth = IMAGE_MAX_WIDTH,
    maxHeight = IMAGE_MAX_HEIGHT,
    quality = DEFAULT_QUALITY,
    maxSizeKB = DEFAULT_MAX_SIZE_KB
  } = options;

  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onerror = () => reject(new Error('Failed to load image'));
    
    img.onload = () => {
      let { width, height } = img;
      
      if (width > maxWidth) {
        height = (height * maxWidth) / width;
        width = maxWidth;
      }
      
      if (height > maxHeight) {
        width = (width * maxHeight) / height;
        height = maxHeight;
      }

      const canvas = document.createElement('canvas');
      canvas.width = width;
      canvas.height = height;
      
      const ctx = canvas.getContext('2d');
      ctx.imageSmoothingEnabled = true;
      ctx.imageSmoothingQuality = 'high';
      ctx.drawImage(img, 0, 0, width, height);

      let currentQuality = quality;
      let result = canvas.toDataURL('image/jpeg', currentQuality);
      
      const maxSizeBytes = maxSizeKB * KB_DIVISOR;
      let attempts = 0;
      
      while (result.length * 0.75 > maxSizeBytes && currentQuality > 0.3 && attempts < 5) {
        currentQuality -= 0.1;
        result = canvas.toDataURL('image/jpeg', currentQuality);
        attempts++;
      }

      resolve(result.split(',')[1]);
    };
    
    // Handle both with and without data URL prefix
    if (base64.startsWith('data:')) {
      img.src = base64;
    } else {
      img.src = `data:image/jpeg;base64,${base64}`;
    }
  });
};

/**
 * Compress image from canvas/video capture
 * @param {HTMLCanvasElement|HTMLVideoElement} source - Canvas or video element
 * @param {Object} options - Compression options
 * @returns {string} - Compressed base64 image
 */
export const compressFromCanvas = (source, options = {}) => {
  const {
    maxWidth = IMAGE_MAX_WIDTH,
    maxHeight = IMAGE_MAX_HEIGHT,
    quality = DEFAULT_QUALITY
  } = options;

  let width, height;
  
  if (source instanceof HTMLVideoElement) {
    width = source.videoWidth;
    height = source.videoHeight;
  } else {
    width = source.width;
    height = source.height;
  }

  if (width > maxWidth) {
    height = (height * maxWidth) / width;
    width = maxWidth;
  }
  
  if (height > maxHeight) {
    width = (width * maxHeight) / height;
    height = maxHeight;
  }

  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  
  const ctx = canvas.getContext('2d');
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = 'high';
  ctx.drawImage(source, 0, 0, width, height);

  const dataUrl = canvas.toDataURL('image/jpeg', quality);
  return dataUrl.split(',')[1];
};

export default compressImage;
