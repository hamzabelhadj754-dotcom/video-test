import React from "react";
import { Composition } from "remotion";
import { Burn, TOTAL } from "./Burn";

export const RemotionRoot: React.FC = () => (
  <Composition id="Burn400" component={Burn} durationInFrames={TOTAL} fps={30} width={1080} height={1920} />
);
