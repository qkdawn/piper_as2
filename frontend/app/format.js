export const fmt=(x,d=2)=>Number.isFinite(x)?x.toFixed(d):'—'
export const num=x=>Number.isFinite(x)?x.toLocaleString('en-US'):'—'
