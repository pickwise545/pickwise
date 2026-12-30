import assert from 'node:assert/strict'
import {
  isConfiguredSiteCode,
  isOutboundHttpUrl,
  outboundEventPath,
  retailerKeyFromHost,
} from '../src/analytics-helpers.js'

assert.equal(isConfiguredSiteCode(''), false)
assert.equal(isConfiguredSiteCode('bad code'), false)
assert.equal(isConfiguredSiteCode('-pickwise'), false)
assert.equal(isConfiguredSiteCode('pickwise'), true)
assert.equal(isConfiguredSiteCode('PickWise'), true)
assert.equal(isConfiguredSiteCode('pickwise545'), true)

assert.equal(retailerKeyFromHost('www.amazon.com'), 'amazon')
assert.equal(retailerKeyFromHost('amzn.to'), 'amazon')
assert.equal(retailerKeyFromHost('www.walmart.com'), 'walmart')
assert.equal(retailerKeyFromHost('www.target.com'), 'target')
assert.equal(retailerKeyFromHost('www.oxo.com'), 'oxo.com')
assert.equal(outboundEventPath('www.amazon.com'), 'outbound-amazon')
assert.equal(outboundEventPath('kitchenedge.com'), 'outbound-kitchenedge.com')

assert.equal(isOutboundHttpUrl('https://www.amazon.com/dp/B00', 'pickwise545.github.io'), true)
assert.equal(isOutboundHttpUrl('guides/index.html', 'pickwise545.github.io'), false)
assert.equal(isOutboundHttpUrl('mailto:Pickwise545@gmail.com', 'pickwise545.github.io'), false)
assert.equal(
  isOutboundHttpUrl('https://pickwise545.github.io/pickwise/about.html', 'pickwise545.github.io'),
  false,
)

console.log('analytics helpers ok')
