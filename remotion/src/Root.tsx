import React from 'react';
import {Composition} from 'remotion';
import {ProductDemo} from './ProductDemo';
import {defaultProductDemoProps} from './types';

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="ProductDemo"
        component={ProductDemo}
        durationInFrames={240}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={defaultProductDemoProps}
      />
    </>
  );
};
