export type PriceTier = 'budget' | 'mid' | 'premium';

export type ProductDemoProps = {
  brand: string;
  name: string;
  priceTier: PriceTier;
  widthIn: number | null;
  depthIn: number | null;
  heightIn: number | null;
  fitNote: string;
  imageSrc: string;
  guideTitle: string;
  disclaimer: string;
  /** Absolute filesystem path to lifestyle I2V mp4 (empty = still Ken Burns). */
  lifestyleClipSrc: string;
  durationInFrames: number;
};

export const defaultProductDemoProps: ProductDemoProps = {
  brand: 'OXO',
  name: 'Good Grips Fridge Organization Bin (8 × 14)',
  priceTier: 'mid',
  widthIn: 8,
  depthIn: 14.8,
  heightIn: 3,
  fitNote: 'Smooth glide base; handle at front for pulling past door bins',
  imageSrc: 'images/products/oxo-good-grips-fridge-organization-bin-8-14.jpg',
  guideTitle: 'Clear Fridge & Freezer Organizer Bins',
  disclaimer: 'AI-generated visualization — not real footage of this product.',
  lifestyleClipSrc: '',
  durationInFrames: 240,
};
