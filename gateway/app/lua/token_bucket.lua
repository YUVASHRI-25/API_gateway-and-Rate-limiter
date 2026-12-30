-- Atomic Token Bucket Rate Limiter
-- KEYS[1]: Redis hash key (e.g., rate_limit:tb:product:user:101)
-- ARGV[1]: capacity (max tokens)
-- ARGV[2]: window_seconds (time to refill full capacity)
-- ARGV[3]: current_timestamp (float seconds)

local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local window_seconds = tonumber(ARGV[2])
local now = tonumber(ARGV[3])

local refill_rate = capacity / window_seconds

local data = redis.call("HMGET", key, "tokens", "last_refill_time")
local tokens = tonumber(data[1])
local last_refill = tonumber(data[2])

if tokens == nil or last_refill == nil then
    tokens = capacity
    last_refill = now
else
    local elapsed = math.max(0, now - last_refill)
    tokens = math.min(capacity, tokens + (elapsed * refill_rate))
    last_refill = now
end

local allowed = 0
local retry_after = 0

if tokens >= 1 then
    tokens = tokens - 1
    allowed = 1
else
    local needed = 1 - tokens
    retry_after = math.max(1, math.ceil(needed / refill_rate))
end

redis.call("HSET", key, "tokens", tostring(tokens), "last_refill_time", tostring(last_refill))
local ttl = math.max(1, math.ceil(window_seconds * 2))
redis.call("EXPIRE", key, ttl)

return {allowed, math.floor(tokens), retry_after}
