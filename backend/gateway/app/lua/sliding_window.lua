-- Atomic Sliding Window Rate Limiter (Sorted Set)
-- KEYS[1]: Redis sorted set key (e.g., rate_limit:sw:order:user:101)
-- ARGV[1]: limit (max requests in window)
-- ARGV[2]: window_seconds
-- ARGV[3]: current_timestamp (float seconds)
-- ARGV[4]: unique_member (e.g., "<timestamp>:<uuid>")

local key = KEYS[1]
local limit = tonumber(ARGV[1])
local window_seconds = tonumber(ARGV[2])
local now = tonumber(ARGV[3])
local member = ARGV[4]

local window_start = now - window_seconds

-- Remove expired requests outside the moving window
redis.call("ZREMRANGEBYSCORE", key, "-inf", window_start)

local current_count = redis.call("ZCARD", key)

if current_count < limit then
    redis.call("ZADD", key, now, member)
    redis.call("EXPIRE", key, math.max(1, math.ceil(window_seconds)))
    local remaining = math.max(0, limit - (current_count + 1))
    return {1, remaining, 0}
end

-- Blocked: calculate retry_after from oldest request in the current window
local oldest = redis.call("ZRANGE", key, 0, 0, "WITHSCORES")
local retry_after = window_seconds
if #oldest >= 2 then
    local oldest_ts = tonumber(oldest[2])
    retry_after = math.max(1, math.ceil((oldest_ts + window_seconds) - now))
end

redis.call("EXPIRE", key, math.max(1, math.ceil(window_seconds)))
return {0, 0, retry_after}
