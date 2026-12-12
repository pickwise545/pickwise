import {Config} from '@remotion/cli/config';

// Manufacturer stills live in the site's public/ tree (never retailer CDNs).
Config.setPublicDir('../public');
Config.setVideoImageFormat('jpeg');
Config.setOverwriteOutput(true);
