import discord
from discord.ext import commands, tasks
import json
import random
from datetime import datetime, timedelta
import os
import asyncio
from keep_alive import keep_alive  # File giữ bot online vĩnh viễn

# ==================== CONFIG ====================
intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(command_prefix='!', intents=intents)
bot.remove_command('help')

DATA_FILE = 'market.json'

def fm(num):
    if num is None: return "0"
    return f"{num:,}".replace(",", ".")

def parse_duration(text):
    text = text.lower().strip()
    if text.endswith('d'): return int(text[:-1])
    elif text.endswith('m'): return int(text[:-1]) * 30
    elif text.endswith('y'): return int(text[:-1]) * 365
    else:
        try: return int(text)
        except: return 7

class Market:
    def __init__(self):
        self.data = self.load()
    
    def load(self):
        if os.path.exists(DATA_FILE):
            with open(DATA_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if "pending_contracts" not in data: data["pending_contracts"] = {}
                if "pending_transfers" not in data: data["pending_transfers"] = {}
                if "last_price_update" not in data: data["last_price_update"] = None
                return data
        return {"members": {}, "history": [], "teams": {}, "pending_contracts": {}, "pending_transfers": {}, "last_price_update": None}
    
    def save(self):
        with open(DATA_FILE, 'w', encoding='utf-8') as f:
            json.dump(self.data, f, indent=4, ensure_ascii=False)
    
    def get(self, uid):
        return self.data["members"].get(str(uid))
    
    def get_team(self, team_name):
        if not team_name: return None
        return self.data["teams"].get(team_name.lower())
    
    def member_exists(self, uid):
        return str(uid) in self.data["members"]
    
    def add_member(self, uid, name, role="Rifler"):
        uid = str(uid)
        if uid not in self.data["members"]:
            self.data["members"][uid] = {
                "name": name, "value": 1000000, "owner": "free_agent",
                "wallet": 1000000, "trades": 0, "banned": False,
                "is_manager": False, "team": None, "role": role,
                "contract": None, "price_history": [1000000],
                "trade_history": [], "joined_date": datetime.now().strftime("%d/%m/%Y")
            }
            self.save()
            return True
        return False
    
    def create_team(self, manager_id, team_name):
        manager_id = str(manager_id)
        manager = self.get(manager_id)
        if not manager: return False, "❌ Bạn chưa đăng ký!"
        if manager.get("banned"): return False, "🚫 Bạn đang bị cấm!"
        if manager.get("team"): return False, f"❌ Bạn đã có team **{manager['team']}**. Dùng `!disband` để giải tán."
        if team_name.lower() in self.data["teams"]: return False, f"❌ Team **{team_name}** đã tồn tại!"
        
        self.data["teams"][team_name.lower()] = {
            "name": team_name, "manager_id": manager_id,
            "manager_name": manager["name"], "players": [],
            "created": datetime.now().strftime("%d/%m/%Y %H:%M")
        }
        manager["is_manager"] = True
        manager["team"] = team_name
        manager["owner"] = manager_id
        self.save()
        return True, f"✅ Team **{team_name}** đã được tạo!\n👔 Manager: {manager['name']}\n💡 Dùng `!offer @player giá thờihạn` để ký player."
    
    def disband_team(self, manager_id):
        manager_id = str(manager_id)
        manager = self.get(manager_id)
        if not manager: return False, "❌ Bạn chưa đăng ký!"
        if not manager.get("team"): return False, "❌ Bạn không có team!"
        
        team_name = manager["team"].lower()
        team = self.data["teams"].get(team_name)
        if team:
            for pid in team["players"]:
                p = self.get(pid)
                if p:
                    p["owner"] = "free_agent"
                    p["team"] = None
                    p["contract"] = None
                    p["value"] = int(p["value"] * random.uniform(0.85, 0.90))
                    p["price_history"].append(p["value"])
            del self.data["teams"][team_name]
        
        manager["is_manager"] = False
        manager["team"] = None
        manager["contract"] = None
        manager["owner"] = "free_agent"
        
        # Xóa tất cả pending contracts và transfers của team
        to_remove_c = [cid for cid, c in self.data.get("pending_contracts", {}).items() if c.get("team","").lower() == team_name]
        for cid in to_remove_c: del self.data["pending_contracts"][cid]
        to_remove_t = [tid for tid, t in self.data.get("pending_transfers", {}).items() if t.get("from_team","").lower() == team_name or t.get("to_team","").lower() == team_name]
        for tid in to_remove_t: del self.data["pending_transfers"][tid]
        
        self.save()
        return True, "✅ Team đã bị giải tán. Tất cả player trở thành Free Agent."
    
    def offer_contract(self, manager_id, target_id, offer_price, duration_days):
        manager_id = str(manager_id)
        target_id = str(target_id)
        manager = self.get(manager_id)
        target = self.get(target_id)
        
        if not manager or not target: return False, "❌ Thành viên chưa đăng ký!"
        if not manager.get("is_manager"): return False, "❌ Bạn phải là Manager!"
        if not manager.get("team"): return False, "❌ Bạn chưa có team!"
        if target.get("is_manager"): return False, "❌ Không thể ký Manager khác!"
        if target.get("banned"): return False, "🚫 Player này đang bị cấm!"
        if target["owner"] == manager_id: return False, "❌ Bạn đã sở hữu player này!"
        if target["owner"] != "free_agent": return False, "❌ Player này không phải Free Agent! Dùng `!offertransfer` để mua từ team khác."
        
        min_price = target["value"]
        if offer_price < min_price: return False, f"❌ Giá tối thiểu là **€{fm(min_price)}** (giá hiện tại)!"
        if manager["wallet"] < offer_price: return False, f"❌ Không đủ tiền! Cần **€{fm(offer_price)}**, bạn có **€{fm(manager['wallet'])}**."
        
        cid = f"c_{datetime.now().timestamp()}"
        sd = datetime.now()
        ed = sd + timedelta(days=duration_days)
        
        self.data["pending_contracts"][cid] = {
            "id": cid, "manager_id": manager_id, "manager_name": manager["name"],
            "team": manager["team"], "target_id": target_id, "target_name": target["name"],
            "target_role": target.get("role","Rifler"), "current_value": target["value"],
            "offer_price": offer_price, "duration_days": duration_days,
            "duration_text": self._fmt_dur(duration_days),
            "start_date": sd.strftime("%d/%m/%Y"), "end_date": ed.strftime("%d/%m/%Y"),
            "created": sd.strftime("%d/%m/%Y %H:%M"), "status": "pending", "type": "free_agent"
        }
        self.save()
        
        diff = offer_price - target["value"]
        pct = (diff / target["value"]) * 100 if target["value"] > 0 else 0
        
        embed = discord.Embed(
            title="📝 HỢP ĐỒNG MỚI (FREE AGENT)",
            description=f"**{manager['team']}** gửi đề nghị hợp đồng đến **{target['name']}**",
            color=0x2ecc71
        )
        embed.add_field(name="⚽ Team", value=manager["team"], inline=True)
        embed.add_field(name="👔 Manager", value=manager["name"], inline=True)
        embed.add_field(name="👤 Player", value=f"{target['name']} ({target.get('role','Rifler')})", inline=True)
        embed.add_field(name="💰 Giá hiện tại", value=f"€{fm(target['value'])}", inline=True)
        embed.add_field(name="💎 Giá offer", value=f"€{fm(offer_price)}" + (f" (+{pct:.1f}%)" if diff > 0 else " (bằng giá)"), inline=True)
        embed.add_field(name="📅 Thời hạn", value=self._fmt_dur(duration_days), inline=True)
        embed.add_field(name="⏰ Hết hạn", value=ed.strftime("%d/%m/%Y"), inline=True)
        embed.add_field(name="📋 ID Offer", value=f"`{cid}`", inline=True)
        embed.add_field(name="📋 Hành động", value=f"<@{target_id}> dùng `!accept {cid}` hoặc `!reject {cid}`", inline=False)
        embed.set_footer(text=f"Ngày gửi: {sd.strftime('%d/%m/%Y %H:%M')}")
        
        return True, embed
    
    def offer_transfer(self, from_manager_id, target_id, offer_price, duration_days):
        """Manager gửi offer chuyển nhượng tới team đang sở hữu player"""
        from_manager_id = str(from_manager_id)
        target_id = str(target_id)
        from_manager = self.get(from_manager_id)
        target = self.get(target_id)
        
        if not from_manager or not target: return False, "❌ Thành viên chưa đăng ký!"
        if not from_manager.get("is_manager"): return False, "❌ Bạn phải là Manager!"
        if not from_manager.get("team"): return False, "❌ Bạn chưa có team!"
        if target.get("is_manager"): return False, "❌ Không thể chuyển nhượng Manager!"
        if target.get("banned"): return False, "🚫 Player này đang bị cấm!"
        if target["owner"] == from_manager_id: return False, "❌ Bạn đã sở hữu player này!"
        if target["owner"] == "free_agent": return False, "❌ Player này là Free Agent! Dùng `!offer` để ký."
        
        # Lấy team hiện tại của player
        current_owner = self.get(target["owner"])
        if not current_owner or not current_owner.get("team"):
            return False, "❌ Chủ sở hữu player không có team!"
        
        to_team = current_owner["team"]
        to_manager_id = target["owner"]
        
        min_price = target["value"]
        if offer_price < min_price: return False, f"❌ Giá tối thiểu là **€{fm(min_price)}** (giá hiện tại)!"
        if from_manager["wallet"] < offer_price: return False, f"❌ Không đủ tiền! Cần **€{fm(offer_price)}**, bạn có **€{fm(from_manager['wallet'])}**."
        
        tid = f"t_{datetime.now().timestamp()}"
        sd = datetime.now()
        ed = sd + timedelta(days=duration_days)
        
        self.data["pending_transfers"][tid] = {
            "id": tid, "from_manager_id": from_manager_id, "from_manager_name": from_manager["name"],
            "from_team": from_manager["team"], "to_manager_id": to_manager_id,
            "to_manager_name": current_owner["name"], "to_team": to_team,
            "target_id": target_id, "target_name": target["name"],
            "target_role": target.get("role","Rifler"), "current_value": target["value"],
            "offer_price": offer_price, "duration_days": duration_days,
            "duration_text": self._fmt_dur(duration_days),
            "start_date": sd.strftime("%d/%m/%Y"), "end_date": ed.strftime("%d/%m/%Y"),
            "created": sd.strftime("%d/%m/%Y %H:%M"), "status": "pending", "type": "transfer"
        }
        self.save()
        
        diff = offer_price - target["value"]
        pct = (diff / target["value"]) * 100 if target["value"] > 0 else 0
        
        embed = discord.Embed(
            title="🔄 CHUYỂN NHƯỢNG",
            description=f"**{from_manager['team']}** muốn mua **{target['name']}** từ **{to_team}**",
            color=0x9b59b6
        )
        embed.add_field(name="⚽ Team mua", value=from_manager["team"], inline=True)
        embed.add_field(name="⚽ Team bán", value=to_team, inline=True)
        embed.add_field(name="👤 Player", value=f"{target['name']} ({target.get('role','Rifler')})", inline=True)
        embed.add_field(name="💰 Giá hiện tại", value=f"€{fm(target['value'])}", inline=True)
        embed.add_field(name="💎 Giá offer", value=f"€{fm(offer_price)}" + (f" (+{pct:.1f}%)" if diff > 0 else " (bằng giá)"), inline=True)
        embed.add_field(name="📅 Thời hạn", value=self._fmt_dur(duration_days), inline=True)
        embed.add_field(name="⏰ Hết hạn", value=ed.strftime("%d/%m/%Y"), inline=True)
        embed.add_field(name="📋 ID Transfer", value=f"`{tid}`", inline=True)
        embed.add_field(name="📋 Hành động", value=f"<@{to_manager_id}> dùng `!accepttransfer {tid}` hoặc `!rejecttransfer {tid}`", inline=False)
        embed.set_footer(text=f"Ngày gửi: {sd.strftime('%d/%m/%Y %H:%M')}")
        
        return True, embed
    
    def cancel_offer(self, manager_id, offer_id):
        """Manager hủy offer đã gửi"""
        manager_id = str(manager_id)
        
        # Tìm trong pending_contracts
        if offer_id in self.data.get("pending_contracts", {}):
            c = self.data["pending_contracts"][offer_id]
            if c["manager_id"] != manager_id:
                return False, "❌ Bạn không phải người gửi offer này!"
            del self.data["pending_contracts"][offer_id]
            self.save()
            return True, f"✅ Đã hủy offer gửi tới **{c['target_name']}**!"
        
        # Tìm trong pending_transfers
        if offer_id in self.data.get("pending_transfers", {}):
            t = self.data["pending_transfers"][offer_id]
            if t["from_manager_id"] != manager_id:
                return False, "❌ Bạn không phải người gửi offer này!"
            del self.data["pending_transfers"][offer_id]
            self.save()
            return True, f"✅ Đã hủy offer chuyển nhượng **{t['target_name']}**!"
        
        return False, "❌ Không tìm thấy offer với ID này!"
    
    def accept_contract(self, player_id, offer_id):
        """Player đồng ý offer từ Free Agent"""
        player_id = str(player_id)
        
        if offer_id not in self.data.get("pending_contracts", {}):
            return False, "❌ Không tìm thấy offer này!"
        
        contract = self.data["pending_contracts"][offer_id]
        if contract["target_id"] != player_id:
            return False, "❌ Offer này không phải dành cho bạn!"
        if contract["status"] != "pending":
            return False, "❌ Offer này đã được xử lý!"
        
        return self._execute_contract(contract, offer_id)
    
    def _execute_contract(self, contract, cid):
        """Thực thi hợp đồng"""
        manager = self.get(contract["manager_id"])
        target = self.get(contract["target_id"])
        team = self.get_team(contract["team"])
        
        if not manager or not target or not team:
            if cid in self.data.get("pending_contracts", {}): del self.data["pending_contracts"][cid]
            self.save()
            return False, "❌ Lỗi: Team hoặc thành viên không tồn tại!"
        
        price = contract["offer_price"]
        if manager["wallet"] < price:
            if cid in self.data.get("pending_contracts", {}): del self.data["pending_contracts"][cid]
            self.save()
            return False, "❌ Manager không đủ tiền!"
        
        manager["wallet"] -= price
        old_val = target["value"]
        
        if price == contract["current_value"]:
            inc = random.uniform(0.10, 0.15)
        else:
            inc = random.uniform(0.05, 0.08)
        
        new_val = int(price * (1 + inc))
        
        target["owner"] = contract["manager_id"]
        target["team"] = contract["team"]
        target["trades"] += 1
        target["value"] = new_val
        target["price_history"].append(new_val)
        target["contract"] = {
            "team": contract["team"], "manager": manager["name"],
            "start_date": contract["start_date"], "end_date": contract["end_date"],
            "duration_days": contract["duration_days"], "duration_text": contract["duration_text"],
            "offer_price": price, "value_at_signing": new_val
        }
        
        if str(contract["target_id"]) not in team["players"]:
            team["players"].append(str(contract["target_id"]))
        
        self.data["history"].append({
            "time": datetime.now().strftime("%d/%m/%Y %H:%M"), "type": "sign",
            "buyer": manager["name"], "buyer_team": manager["team"],
            "target": target["name"], "target_role": target.get("role","Rifler"),
            "seller": "Free Agent", "price": price, "old_value": old_val,
            "new_value": new_val, "increase": f"{inc*100:.1f}%",
            "duration": contract["duration_text"], "end_date": contract["end_date"]
        })
        target["trade_history"].append({
            "time": datetime.now().strftime("%d/%m/%Y %H:%M"), "type": "signed",
            "team": manager["team"], "price": price, "new_value": new_val,
            "increase": f"{inc*100:.1f}%", "duration": contract["duration_text"],
            "end_date": contract["end_date"]
        })
        
        if cid in self.data.get("pending_contracts", {}): del self.data["pending_contracts"][cid]
        self.save()
        
        embed = discord.Embed(
            title="✅ ĐÃ KÝ HỢP ĐỒNG",
            description=f"**{target['name']}** chính thức gia nhập **{contract['team']}**",
            color=0x2ecc71
        )
        embed.add_field(name="👤 Player", value=f"{target['name']} ({target.get('role','Rifler')})", inline=True)
        embed.add_field(name="⚽ Team", value=contract["team"], inline=True)
        embed.add_field(name="💰 Giá ký", value=f"€{fm(price)}", inline=True)
        embed.add_field(name="📈 Giá trị mới", value=f"€{fm(new_val)} (+{inc*100:.1f}%)", inline=True)
        embed.add_field(name="📅 Thời hạn", value=contract["duration_text"], inline=True)
        embed.add_field(name="⏰ Hết hạn", value=contract["end_date"], inline=True)
        embed.set_footer(text=f"Ngày ký: {contract['start_date']}")
        
        return True, embed
    
    def reject_contract(self, player_id, offer_id):
        """Player từ chối offer"""
        player_id = str(player_id)
        
        if offer_id not in self.data.get("pending_contracts", {}):
            return False, "❌ Không tìm thấy offer này!"
        
        c = self.data["pending_contracts"][offer_id]
        if c["target_id"] != player_id:
            return False, "❌ Offer này không phải dành cho bạn!"
        
        team = c["team"]
        del self.data["pending_contracts"][offer_id]
        self.save()
        return True, f"❌ Đã từ chối offer từ **{team}**!"
    
    def accept_transfer(self, to_manager_id, transfer_id):
        """Team bán đồng ý chuyển nhượng"""
        to_manager_id = str(to_manager_id)
        
        if transfer_id not in self.data.get("pending_transfers", {}):
            return False, "❌ Không tìm thấy offer chuyển nhượng này!"
        
        t = self.data["pending_transfers"][transfer_id]
        if t["to_manager_id"] != to_manager_id:
            return False, "❌ Offer này không phải gửi cho team của bạn!"
        if t["status"] != "pending":
            return False, "❌ Offer này đã được xử lý!"
        
        return self._execute_transfer(t, transfer_id)
    
    def _execute_transfer(self, t, tid):
        """Thực thi chuyển nhượng"""
        from_manager = self.get(t["from_manager_id"])
        to_manager = self.get(t["to_manager_id"])
        target = self.get(t["target_id"])
        from_team = self.get_team(t["from_team"])
        to_team = self.get_team(t["to_team"])
        
        if not from_manager or not to_manager or not target:
            if tid in self.data.get("pending_transfers", {}): del self.data["pending_transfers"][tid]
            self.save()
            return False, "❌ Lỗi: Thành viên không tồn tại!"
        
        price = t["offer_price"]
        if from_manager["wallet"] < price:
            if tid in self.data.get("pending_transfers", {}): del self.data["pending_transfers"][tid]
            self.save()
            return False, "❌ Team mua không đủ tiền!"
        
        # Thanh toán
        from_manager["wallet"] -= price
        to_manager["wallet"] += price
        
        old_val = target["value"]
        
        # Tăng giá trị player
        if price == t["current_value"]:
            inc = random.uniform(0.10, 0.15)
        else:
            inc = random.uniform(0.05, 0.08)
        
        new_val = int(price * (1 + inc))
        
        # Xóa khỏi team cũ
        if to_team and str(t["target_id"]) in to_team["players"]:
            to_team["players"].remove(str(t["target_id"]))
        
        # Chuyển sang team mới
        target["owner"] = t["from_manager_id"]
        target["team"] = t["from_team"]
        target["trades"] += 1
        target["value"] = new_val
        target["price_history"].append(new_val)
        target["contract"] = {
            "team": t["from_team"], "manager": from_manager["name"],
            "start_date": t["start_date"], "end_date": t["end_date"],
            "duration_days": t["duration_days"], "duration_text": t["duration_text"],
            "offer_price": price, "value_at_signing": new_val
        }
        
        if from_team and str(t["target_id"]) not in from_team["players"]:
            from_team["players"].append(str(t["target_id"]))
        
        self.data["history"].append({
            "time": datetime.now().strftime("%d/%m/%Y %H:%M"), "type": "transfer",
            "buyer": from_manager["name"], "buyer_team": t["from_team"],
            "seller": to_manager["name"], "seller_team": t["to_team"],
            "target": target["name"], "target_role": target.get("role","Rifler"),
            "price": price, "old_value": old_val, "new_value": new_val,
            "increase": f"{inc*100:.1f}%", "duration": t["duration_text"],
            "end_date": t["end_date"]
        })
        target["trade_history"].append({
            "time": datetime.now().strftime("%d/%m/%Y %H:%M"), "type": "transferred",
            "from_team": t["to_team"], "to_team": t["from_team"],
            "price": price, "new_value": new_val,
            "increase": f"{inc*100:.1f}%", "duration": t["duration_text"]
        })
        
        if tid in self.data.get("pending_transfers", {}): del self.data["pending_transfers"][tid]
        self.save()
        
        embed = discord.Embed(
            title="✅ CHUYỂN NHƯỢNG THÀNH CÔNG",
            description=f"**{target['name']}** chuyển từ **{t['to_team']}** sang **{t['from_team']}**",
            color=0x2ecc71
        )
        embed.add_field(name="👤 Player", value=f"{target['name']} ({target.get('role','Rifler')})", inline=True)
        embed.add_field(name="⚽ Team cũ", value=t["to_team"], inline=True)
        embed.add_field(name="⚽ Team mới", value=t["from_team"], inline=True)
        embed.add_field(name="💰 Giá chuyển nhượng", value=f"€{fm(price)}", inline=True)
        embed.add_field(name="📈 Giá trị mới", value=f"€{fm(new_val)} (+{inc*100:.1f}%)", inline=True)
        embed.add_field(name="📅 Hợp đồng", value=t["duration_text"], inline=True)
        embed.add_field(name="⏰ Hết hạn", value=t["end_date"], inline=True)
        embed.set_footer(text=f"Ngày chuyển nhượng: {datetime.now().strftime('%d/%m/%Y %H:%M')}")
        
        return True, embed
    
    def reject_transfer(self, to_manager_id, transfer_id):
        """Team bán từ chối chuyển nhượng"""
        to_manager_id = str(to_manager_id)
        
        if transfer_id not in self.data.get("pending_transfers", {}):
            return False, "❌ Không tìm thấy offer chuyển nhượng này!"
        
        t = self.data["pending_transfers"][transfer_id]
        if t["to_manager_id"] != to_manager_id:
            return False, "❌ Offer này không phải gửi cho team của bạn!"
        
        from_team = t["from_team"]
        del self.data["pending_transfers"][transfer_id]
        self.save()
        return True, f"❌ Đã từ chối chuyển nhượng từ **{from_team}**!"
    
    def _fmt_dur(self, days):
        if days >= 365:
            y, r = divmod(days, 365)
            return f"{y} năm" + (f" {r} ngày" if r else "")
        elif days >= 30:
            m, r = divmod(days, 30)
            return f"{m} tháng" + (f" {r} ngày" if r else "")
        return f"{days} ngày"
    
    def sell_player(self, seller_id, target_id):
        seller_id = str(seller_id)
        target_id = str(target_id)
        seller = self.get(seller_id)
        target = self.get(target_id)
        
        if not seller or not target: return "❌ Thành viên chưa đăng ký!", 0
        if not seller.get("is_manager"): return "❌ Bạn phải là Manager!", 0
        if target["owner"] != seller_id: return "❌ Bạn không sở hữu player này!", 0
        if target.get("is_manager"): return "❌ Không thể bán Manager!", 0
        
        team = self.get_team(seller.get("team"))
        old_val = target["value"]
        sell_price = int(old_val * random.uniform(0.85, 0.90))
        
        seller["wallet"] += sell_price
        target["owner"] = "free_agent"
        target["team"] = None
        target["contract"] = None
        target["value"] = sell_price
        target["price_history"].append(sell_price)
        
        if team and target_id in team["players"]: team["players"].remove(target_id)
        
        # Hủy pending transfers liên quan đến player này
        to_remove = [tid for tid, t in self.data.get("pending_transfers", {}).items() if t["target_id"] == target_id]
        for tid in to_remove: del self.data["pending_transfers"][tid]
        
        self.data["history"].append({
            "time": datetime.now().strftime("%d/%m/%Y %H:%M"), "type": "sell",
            "seller": seller["name"], "seller_team": seller["team"],
            "target": target["name"], "target_role": target.get("role","Rifler"),
            "old_value": old_val, "sell_price": sell_price
        })
        target["trade_history"].append({
            "time": datetime.now().strftime("%d/%m/%Y %H:%M"), "type": "sold",
            "seller": seller["name"], "team": seller["team"], "price": sell_price
        })
        self.save()
        
        embed = discord.Embed(title="💰 ĐÃ BÁN PLAYER", description=f"**{target['name']}** đã trở thành Free Agent", color=0xe67e22)
        embed.add_field(name="👤 Player", value=target["name"], inline=True)
        embed.add_field(name="💵 Giá cũ", value=f"€{fm(old_val)}", inline=True)
        embed.add_field(name="💰 Giá bán", value=f"€{fm(sell_price)} (-{100-int((sell_price/old_val)*100)}%)", inline=True)
        embed.add_field(name="📌 Trạng thái", value="🆓 Free Agent", inline=True)
        embed.set_footer(text=f"Ngày bán: {datetime.now().strftime('%d/%m/%Y %H:%M')}")
        
        return embed, sell_price
    
    def buy_player_direct(self, buyer_id, target_id):
        buyer_id = str(buyer_id)
        target_id = str(target_id)
        buyer = self.get(buyer_id)
        target = self.get(target_id)
        
        if not buyer or not target: return "❌ Thành viên chưa đăng ký!", 0
        if not buyer.get("is_manager"): return "❌ Bạn phải có team!", 0
        if not buyer.get("team"): return "❌ Bạn chưa có team!", 0
        if target.get("banned"): return "🚫 Player này đang bị cấm!", 0
        if target.get("is_manager"): return "❌ Không thể mua Manager!", 0
        if target["owner"] == buyer_id: return "❌ Bạn đã sở hữu player này!", 0
        
        team = self.get_team(buyer["team"])
        if not team: return "❌ Team không tồn tại!", 0
        
        price = target["value"]
        if buyer["wallet"] < price: return f"❌ Không đủ tiền! Cần €{fm(price)}, bạn có €{fm(buyer['wallet'])}", 0
        
        old_owner = target["owner"]
        if old_owner != "free_agent":
            oo = self.get(old_owner)
            if oo:
                oo["wallet"] += price
                ot = self.get_team(oo.get("team"))
                if ot and target_id in ot["players"]: ot["players"].remove(target_id)
        
        buyer["wallet"] -= price
        inc = random.uniform(0.10, 0.15)
        new_val = int(price * (1 + inc))
        
        target["owner"] = buyer_id
        target["team"] = buyer["team"]
        target["trades"] += 1
        target["contract"] = None
        target["value"] = new_val
        target["price_history"].append(new_val)
        
        if target_id not in team["players"]: team["players"].append(target_id)
        
        self.data["history"].append({
            "time": datetime.now().strftime("%d/%m/%Y %H:%M"), "type": "buy",
            "buyer": buyer["name"], "buyer_team": buyer["team"],
            "target": target["name"], "target_role": target.get("role","Rifler"),
            "seller": "Free Agent" if old_owner == "free_agent" else (self.get(old_owner)["name"] if self.get(old_owner) else "Unknown"),
            "price": price, "new_value": new_val, "increase": f"{inc*100:.1f}%"
        })
        target["trade_history"].append({
            "time": datetime.now().strftime("%d/%m/%Y %H:%M"), "type": "bought",
            "buyer": buyer["name"], "team": buyer["team"], "price": price, "new_value": new_val
        })
        self.save()
        
        embed = discord.Embed(title="🎯 ĐÃ MUA PLAYER", description=f"**{target['name']}** gia nhập **{buyer['team']}**", color=0x2ecc71)
        embed.add_field(name="👤 Player", value=target["name"], inline=True)
        embed.add_field(name="⚽ Team", value=buyer["team"], inline=True)
        embed.add_field(name="💰 Giá mua", value=f"€{fm(price)}", inline=True)
        embed.add_field(name="📈 Giá trị mới", value=f"€{fm(new_val)} (+{inc*100:.1f}%)", inline=True)
        embed.set_footer(text=f"Ngày mua: {datetime.now().strftime('%d/%m/%Y %H:%M')}")
        
        return embed, price
    
    def get_free_agents(self):
        return [(uid, d) for uid, d in self.data["members"].items() if d.get("owner") == "free_agent" and not d.get("banned") and not d.get("is_manager")]
    
    def get_offers_for_player(self, pid):
        """Lấy tất cả offer cho player (cả free agent và transfer)"""
        offers = []
        for cid, c in self.data.get("pending_contracts", {}).items():
            if c["target_id"] == str(pid) and c["status"] == "pending":
                offers.append({**c, "offer_type": "free_agent", "offer_id": cid})
        for tid, t in self.data.get("pending_transfers", {}).items():
            if t["target_id"] == str(pid) and t["status"] == "pending":
                offers.append({**t, "offer_type": "transfer", "offer_id": tid})
        return offers
    
    def get_pending_for_manager(self, mid):
        """Lấy tất cả offer mà manager đã gửi"""
        offers = []
        for cid, c in self.data.get("pending_contracts", {}).items():
            if c["manager_id"] == str(mid) and c["status"] == "pending":
                offers.append({**c, "offer_type": "free_agent", "offer_id": cid})
        for tid, t in self.data.get("pending_transfers", {}).items():
            if t["from_manager_id"] == str(mid) and t["status"] == "pending":
                offers.append({**t, "offer_type": "transfer", "offer_id": tid})
        return offers
    
    def get_pending_transfers_for_manager(self, mid):
        """Lấy transfer offer gửi đến manager"""
        transfers = []
        for tid, t in self.data.get("pending_transfers", {}).items():
            if t["to_manager_id"] == str(mid) and t["status"] == "pending":
                transfers.append({**t, "offer_id": tid})
        return transfers
    
    def update_prices_daily(self):
        is_weekend = datetime.now().strftime("%A") in ["Saturday", "Sunday"]
        for uid, data in self.data["members"].items():
            if data.get("banned") or data.get("is_manager"): continue
            pct = random.uniform(-0.10, 0.15) if is_weekend else random.uniform(-0.03, 0.05)
            data["value"] = max(100000, int(data["value"] * (1 + pct)))
            data["price_history"].append(data["value"])
            if len(data["price_history"]) > 50: data["price_history"] = data["price_history"][-50:]
        self.data["last_price_update"] = datetime.now().isoformat()
        self.save()

market = Market()

# ==================== KEEP ALIVE ====================
# Tạo file keep_alive.py riêng
try:
    from keep_alive import keep_alive
    keep_alive()
    print("✅ Keep alive server đã chạy!")
except:
    print("⚠️ Không tìm thấy keep_alive.py, bot vẫn chạy bình thường")

# ==================== DAILY TASK ====================
@tasks.loop(hours=24)
async def daily_price_update():
    if datetime.now().hour == 0:
        market.update_prices_daily()
        print(f"✅ Đã cập nhật giá lúc {datetime.now().strftime('%H:%M')}")

@daily_price_update.before_loop
async def before_daily():
    await bot.wait_until_ready()
    now = datetime.now()
    target = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if now > target: target += timedelta(days=1)
    await asyncio.sleep((target - now).total_seconds())

# ==================== EVENTS ====================
@bot.event
async def on_ready():
    print(f'✅ Bot đã online: {bot.user}')
    last = market.data.get("last_price_update")
    if not last or datetime.fromisoformat(last).date() < datetime.now().date():
        print('🔄 Đang cập nhật giá lần đầu...')
        market.update_prices_daily()
    daily_price_update.start()

@bot.event
async def on_message(msg):
    if msg.author.bot: return
    await bot.process_commands(msg)

@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, (commands.MissingPermissions, commands.CommandNotFound)): return
    elif isinstance(error, commands.MissingRequiredArgument):
        await ctx.send("❌ Thiếu tham số. Dùng `!help` để xem hướng dẫn.")
    elif isinstance(error, commands.MemberNotFound):
        await ctx.send("❌ Không tìm thấy thành viên.")
    elif isinstance(error, commands.BadArgument):
        await ctx.send("❌ Sai tham số. Dùng `!help` để xem hướng dẫn.")

# ==================== ADMIN ====================
@bot.command(name='register')
@commands.has_permissions(administrator=True)
async def register(ctx, member: discord.Member, role: str = "Rifler"):
    role = role.capitalize()
    if role == "Igl": role = "IGL"
    if role not in ["Awper", "Rifler", "IGL"]: role = "Rifler"
    
    if market.member_exists(member.id):
        await ctx.send(f"❌ **{member.name}** đã đăng ký rồi!")
        return
    
    market.add_member(member.id, member.name, role)
    emoji = {"Awper": "🎯", "Rifler": "🔫", "IGL": "🧠"}
    
    embed = discord.Embed(title="✅ ĐĂNG KÝ THÀNH CÔNG", description=f"**{member.name}** đã được thêm vào thị trường chuyển nhượng", color=0x2ecc71)
    embed.add_field(name="👤 Thành viên", value=member.mention, inline=True)
    embed.add_field(name="💰 Giá khởi điểm", value="€1.000.000", inline=True)
    embed.add_field(name="💳 Ví", value="€1.000.000", inline=True)
    embed.add_field(name="🎭 Vai trò", value=f"{emoji.get(role,'')} {role}", inline=True)
    embed.add_field(name="📌 Trạng thái", value="🆓 Free Agent", inline=True)
    embed.add_field(name="📅 Ngày tham gia", value=datetime.now().strftime("%d/%m/%Y"), inline=True)
    embed.set_footer(text=f"Đăng ký bởi: {ctx.author.name}")
    await ctx.send(embed=embed)

@bot.command(name='setvalue')
@commands.has_permissions(administrator=True)
async def setvalue(ctx, member: discord.Member, value: int):
    m = market.get(member.id)
    if not m: await ctx.send("❌ Chưa đăng ký!"); return
    old = m["value"]
    m["value"] = value
    m["price_history"].append(value)
    market.save()
    embed = discord.Embed(title="🔧 CẬP NHẬT GIÁ", color=0x3498db)
    embed.add_field(name="👤 Thành viên", value=member.name, inline=True)
    embed.add_field(name="💵 Giá cũ", value=f"€{fm(old)}", inline=True)
    embed.add_field(name="💰 Giá mới", value=f"€{fm(value)}", inline=True)
    await ctx.send(embed=embed)

@bot.command(name='addmoney')
@commands.has_permissions(administrator=True)
async def addmoney(ctx, member: discord.Member, amount: int):
    m = market.get(member.id)
    if not m: await ctx.send("❌ Chưa đăng ký!"); return
    m["wallet"] += amount
    market.save()
    embed = discord.Embed(title="💳 THÊM TIỀN", color=0x2ecc71)
    embed.add_field(name="👤 Thành viên", value=member.name, inline=True)
    embed.add_field(name="💵 Số tiền thêm", value=f"€{fm(amount)}", inline=True)
    embed.add_field(name="💰 Ví hiện tại", value=f"€{fm(m['wallet'])}", inline=True)
    await ctx.send(embed=embed)

@bot.command(name='reset')
@commands.has_permissions(administrator=True)
async def reset(ctx, member: discord.Member):
    m = market.get(member.id)
    if not m: await ctx.send("❌ Chưa đăng ký!"); return
    if m.get("team"): market.disband_team(member.id)
    m.update({"value": 1000000, "owner": "free_agent", "wallet": 1000000, "trades": 0, "banned": False, "is_manager": False, "team": None, "contract": None, "price_history": [1000000], "trade_history": []})
    market.save()
    embed = discord.Embed(title="🔄 ĐÃ RESET", description=f"**{member.name}** về trạng thái mặc định", color=0xe74c3c)
    embed.add_field(name="💰 Giá", value="€1.000.000", inline=True)
    embed.add_field(name="💳 Ví", value="€1.000.000", inline=True)
    embed.add_field(name="📌 Trạng thái", value="🆓 Free Agent", inline=True)
    await ctx.send(embed=embed)

@bot.command(name='ban')
@commands.has_permissions(administrator=True)
async def ban(ctx, member: discord.Member):
    m = market.get(member.id)
    if not m: await ctx.send("❌ Chưa đăng ký!"); return
    m["banned"] = True; market.save()
    await ctx.send(embed=discord.Embed(title="🚫 ĐÃ CẤM", description=f"**{member.name}** bị cấm giao dịch", color=0xe74c3c))

@bot.command(name='unban')
@commands.has_permissions(administrator=True)
async def unban(ctx, member: discord.Member):
    m = market.get(member.id)
    if not m: await ctx.send("❌ Chưa đăng ký!"); return
    m["banned"] = False; market.save()
    await ctx.send(embed=discord.Embed(title="✅ ĐÃ BỎ CẤM", description=f"**{member.name}** có thể giao dịch lại", color=0x2ecc71))

@bot.command(name='setrole')
@commands.has_permissions(administrator=True)
async def setrole(ctx, member: discord.Member, role: str):
    m = market.get(member.id)
    if not m: await ctx.send("❌ Chưa đăng ký!"); return
    role = role.capitalize()
    if role == "Igl": role = "IGL"
    if role not in ["Awper", "Rifler", "IGL"]: await ctx.send("❌ Không hợp lệ!"); return
    m["role"] = role; market.save()
    emoji = {"Awper": "🎯", "Rifler": "🔫", "IGL": "🧠"}
    await ctx.send(embed=discord.Embed(title="🔄 ĐỔI VAI TRÒ", description=f"{member.name}: {emoji.get(role,'')} **{role}**", color=0x3498db))

@bot.command(name='forceupdate')
@commands.has_permissions(administrator=True)
async def forceupdate(ctx):
    market.update_prices_daily()
    wd = "Cuối tuần (mạnh)" if datetime.now().strftime("%A") in ["Saturday", "Sunday"] else "Ngày thường (nhẹ)"
    await ctx.send(embed=discord.Embed(title="🔄 CẬP NHẬT GIÁ", description=f"Đã cập nhật - {wd}", color=0x3498db))

# ==================== TEAM ====================
@bot.command(name='createteam')
async def createteam(ctx, *, team_name: str):
    m = market.get(ctx.author.id)
    if not m: await ctx.send("❌ Bạn chưa đăng ký!"); return
    if m.get("banned"): await ctx.send("🚫 Bạn đang bị cấm!"); return
    ok, msg = market.create_team(ctx.author.id, team_name)
    await ctx.send(msg)

@bot.command(name='disband')
async def disband(ctx):
    ok, msg = market.disband_team(ctx.author.id)
    await ctx.send(msg)

@bot.command(name='myteam')
async def myteam(ctx):
    m = market.get(ctx.author.id)
    if not m or not m.get("team"): await ctx.send("❌ Bạn chưa có team!"); return
    team = market.get_team(m["team"])
    if not team: await ctx.send("❌ Team không tồn tại!"); return
    
    emoji = {"Awper": "🎯", "Rifler": "🔫", "IGL": "🧠"}
    embed = discord.Embed(title=f"⚽ TEAM: {team['name']}", description=f"👔 Manager: **{m['name']}**", color=0x3498db)
    embed.add_field(name="📅 Ngày tạo", value=team["created"], inline=True)
    embed.add_field(name="💳 Ngân sách", value=f"€{fm(m['wallet'])}", inline=True)
    embed.add_field(name="👥 Số player", value=str(len(team["players"])), inline=True)
    
    if team["players"]:
        total = 0; txt = ""
        for pid in team["players"]:
            p = market.get(pid)
            if p:
                e = emoji.get(p.get("role",""), "")
                ci = f" | ⏰ HH: {p['contract']['end_date']}" if p.get("contract") else ""
                txt += f"{e} **{p['name']}**: €{fm(p['value'])}{ci}\n"
                total += p["value"]
        embed.add_field(name="📋 Đội hình", value=txt, inline=False)
        embed.add_field(name="💎 Tổng giá trị", value=f"€{fm(total)}", inline=True)
    else:
        embed.add_field(name="📋 Đội hình", value="Chưa có player nào", inline=False)
    
    await ctx.send(embed=embed)

@bot.command(name='teams')
async def teams(ctx):
    if not market.data["teams"]: await ctx.send("❌ Chưa có team nào!"); return
    embed = discord.Embed(title="⚽ DANH SÁCH TEAM", color=0x3498db)
    for t in market.data["teams"].values():
        embed.add_field(name=f"⚽ {t['name']}", value=f"👔 {t['manager_name']}\n👥 {len(t['players'])} player\n📅 {t['created']}", inline=True)
    await ctx.send(embed=embed)

# ==================== OFFER & TRANSFER ====================
@bot.command(name='offer')
async def offer(ctx, target: discord.Member, price: int, duration: str):
    """Gửi offer cho Free Agent"""
    m = market.get(ctx.author.id)
    if not m or not m.get("is_manager"): await ctx.send("❌ Bạn phải là Manager!"); return
    if not market.get(target.id): await ctx.send(f"❌ {target.name} chưa đăng ký!"); return
    
    days = parse_duration(duration)
    ok, result = market.offer_contract(ctx.author.id, target.id, price, days)
    if ok: await ctx.send(embed=result)
    else: await ctx.send(result)

@bot.command(name='offertransfer')
async def offertransfer(ctx, target: discord.Member, price: int, duration: str):
    """Gửi offer chuyển nhượng tới team đang sở hữu player"""
    m = market.get(ctx.author.id)
    if not m or not m.get("is_manager"): await ctx.send("❌ Bạn phải là Manager!"); return
    if not market.get(target.id): await ctx.send(f"❌ {target.name} chưa đăng ký!"); return
    
    target_data = market.get(target.id)
    if target_data["owner"] == "free_agent":
        await ctx.send("❌ Player này là Free Agent! Dùng `!offer` để ký trực tiếp."); return
    
    days = parse_duration(duration)
    ok, result = market.offer_transfer(ctx.author.id, target.id, price, days)
    if ok: await ctx.send(embed=result)
    else: await ctx.send(result)

@bot.command(name='cancel')
async def cancel(ctx, offer_id: str):
    """Hủy offer đã gửi"""
    ok, msg = market.cancel_offer(ctx.author.id, offer_id)
    await ctx.send(msg)

@bot.command(name='accept')
async def accept(ctx, offer_id: str):
    """Đồng ý offer từ Free Agent"""
    ok, result = market.accept_contract(ctx.author.id, offer_id)
    if ok: await ctx.send(embed=result)
    else: await ctx.send(result)

@bot.command(name='reject')
async def reject(ctx, offer_id: str):
    """Từ chối offer từ Free Agent"""
    ok, msg = market.reject_contract(ctx.author.id, offer_id)
    await ctx.send(msg)

@bot.command(name='accepttransfer')
async def accepttransfer(ctx, transfer_id: str):
    """Đồng ý chuyển nhượng"""
    ok, result = market.accept_transfer(ctx.author.id, transfer_id)
    if ok: await ctx.send(embed=result)
    else: await ctx.send(result)

@bot.command(name='rejecttransfer')
async def rejecttransfer(ctx, transfer_id: str):
    """Từ chối chuyển nhượng"""
    ok, msg = market.reject_transfer(ctx.author.id, transfer_id)
    await ctx.send(msg)

@bot.command(name='myoffers')
async def myoffers(ctx):
    """Xem tất cả offer đang chờ bạn (dành cho player)"""
    offers = market.get_offers_for_player(ctx.author.id)
    if not offers:
        await ctx.send("📋 Bạn không có offer nào đang chờ!")
        return
    
    embed = discord.Embed(title="📋 OFFER ĐANG CHỜ", description=f"Bạn có **{len(offers)}** offer", color=0xf39c12)
    
    for o in offers[:10]:
        if o["offer_type"] == "free_agent":
            embed.add_field(
                name=f"📝 Free Agent Offer: {o['offer_id']}",
                value=f"⚽ Team: **{o['team']}**\n💰 Giá: €{fm(o['offer_price'])} | 📅 {o['duration_text']}\n⏰ Hết hạn: {o['end_date']}\nDùng: `!accept {o['offer_id']}` hoặc `!reject {o['offer_id']}`",
                inline=False
            )
        else:
            embed.add_field(
                name=f"🔄 Transfer Offer: {o['offer_id']}",
                value=f"⚽ Từ: **{o['from_team']}**\n💰 Giá: €{fm(o['offer_price'])} | 📅 {o['duration_text']}\n⏰ Hết hạn: {o['end_date']}\nDùng: `!accepttransfer {o['offer_id']}` hoặc `!rejecttransfer {o['offer_id']}`",
                inline=False
            )
    
    await ctx.send(embed=embed)

@bot.command(name='pending')
async def pending(ctx):
    """Xem offer đã gửi (dành cho manager)"""
    offers = market.get_pending_for_manager(ctx.author.id)
    
    # Thêm transfer offers gửi đến manager
    transfers = market.get_pending_transfers_for_manager(ctx.author.id)
    all_offers = offers + transfers
    
    if not all_offers:
        await ctx.send("📋 Không có offer nào!")
        return
    
    embed = discord.Embed(title="📤 OFFER CỦA BẠN", color=0xe67e22)
    
    for o in offers:
        embed.add_field(
            name=f"📤 {o['offer_id']}",
            value=f"Gửi tới: **{o.get('target_name','?')}**\nLoại: {o.get('offer_type','?')}\n💰 €{fm(o.get('offer_price',0))} | 📅 {o.get('duration_text','?')}",
            inline=False
        )
    
    for t in transfers:
        if t.get("offer_type") != "transfer":
            embed.add_field(
                name=f"📥 {t['offer_id']}",
                value=f"Nhận từ: **{t.get('from_team','?')}**\nPlayer: **{t.get('target_name','?')}**\n💰 €{fm(t.get('offer_price',0))} | 📅 {t.get('duration_text','?')}",
                inline=False
            )
    
    await ctx.send(embed=embed)

# ==================== USER ====================
@bot.command(name='buy')
async def buy(ctx, target: discord.Member):
    result, price = market.buy_player_direct(ctx.author.id, target.id)
    if isinstance(result, str): await ctx.send(result)
    else: await ctx.send(embed=result)

@bot.command(name='sell')
async def sell(ctx, target: discord.Member):
    result, price = market.sell_player(ctx.author.id, target.id)
    if isinstance(result, str): await ctx.send(result)
    else: await ctx.send(embed=result)

@bot.command(name='value')
async def value(ctx, member: discord.Member = None):
    if member is None: member = ctx.author
    m = market.get(member.id)
    if not m: await ctx.send(f"❌ {member.name} chưa đăng ký!"); return
    
    owner_name = "🆓 Free Agent" if m["owner"] == "free_agent" else (ctx.guild.get_member(int(m["owner"])).name if ctx.guild.get_member(int(m["owner"])) else "Không rõ")
    emoji = {"Awper": "🎯", "Rifler": "🔫", "IGL": "🧠"}
    role = f"{emoji.get(m.get('role',''), '')} {m.get('role','Rifler')}"
    
    if m.get("is_manager"): status = "👔 Manager"
    elif m.get("banned"): status = "🚫 Bị cấm"
    elif m["owner"] == "free_agent": status = "🆓 Free Agent"
    else: status = "✅ Đã ký"
    
    embed = discord.Embed(title=f"📊 THÔNG TIN: {member.name}", description=f"🎭 {role} | {status}", color=0xf1c40f)
    embed.add_field(name="💰 Giá trị", value=f"€{fm(m['value'])}", inline=True)
    embed.add_field(name="💳 Ví", value=f"€{fm(m['wallet'])}", inline=True)
    embed.add_field(name="👤 Chủ sở hữu", value=owner_name, inline=True)
    embed.add_field(name="⚽ Team", value=m.get("team") or "Không có", inline=True)
    embed.add_field(name="🔄 Số giao dịch", value=str(m["trades"]), inline=True)
    embed.add_field(name="📅 Ngày tham gia", value=m.get("joined_date", "Không rõ"), inline=True)
    
    if m.get("contract"):
        c = m["contract"]
        embed.add_field(name="📝 HỢP ĐỒNG", value=f"⚽ Team: **{c['team']}**\n👔 Manager: {c['manager']}\n📅 Thời hạn: {c['duration_text']}\n📅 Ngày ký: {c['start_date']}\n⏰ Hết hạn: {c['end_date']}\n💰 Giá lúc ký: €{fm(c['value_at_signing'])}", inline=False)
    
    ph = m.get("price_history", [])
    if len(ph) > 1:
        recent = ph[-5:]
        txt = " → ".join([f"€{fm(p)}" for p in recent])
        embed.add_field(name="📈 Lịch sử giá (5 lần cuối)", value=txt, inline=False)
    
    if m.get("trade_history"):
        txt = ""
        for t in m["trade_history"][-5:]:
            if t.get("type") == "signed": txt += f"📝 Ký {t['team']}: €{fm(t['price'])}\n"
            elif t.get("type") == "transferred": txt += f"🔄 {t['from_team']}→{t['to_team']}: €{fm(t['price'])}\n"
            elif t.get("type") == "sold": txt += f"💰 Bị bán: €{fm(t['price'])}\n"
            elif t.get("type") == "bought": txt += f"🔄 Được mua: €{fm(t['price'])}\n"
        if txt: embed.add_field(name="📋 Giao dịch gần đây", value=txt, inline=False)
    
    await ctx.send(embed=embed)

@bot.command(name='leaderboard')
async def leaderboard(ctx):
    players = [(uid, d) for uid, d in market.data["members"].items() if not d.get("banned") and not d.get("is_manager")]
    players.sort(key=lambda x: x[1]["value"], reverse=True)
    if not players: await ctx.send("❌ Chưa có player!"); return
    
    emoji = {"Awper": "🎯", "Rifler": "🔫", "IGL": "🧠"}
    embed = discord.Embed(title="🏆 BẢNG XẾP HẠNG", color=0x3498db)
    for i, (uid, d) in enumerate(players[:10], 1):
        mem = ctx.guild.get_member(int(uid)); name = mem.name if mem else d["name"]
        owner = "🆓" if d["owner"] == "free_agent" else (ctx.guild.get_member(int(d["owner"])).name if ctx.guild.get_member(int(d["owner"])) else "?")
        team = f" | {d['team']}" if d.get("team") else ""
        embed.add_field(name=f"#{i} {emoji.get(d.get('role',''),'')} {name}", value=f"€{fm(d['value'])} | {owner}{team} | {d['trades']} gd", inline=False)
    await ctx.send(embed=embed)

@bot.command(name='portfolio')
async def portfolio(ctx, member: discord.Member = None):
    if member is None: member = ctx.author
    m = market.get(member.id)
    if not m: await ctx.send("❌ Chưa đăng ký!"); return
    
    if m.get("is_manager") and m.get("team"):
        team = market.get_team(m["team"])
        if team:
            emoji = {"Awper": "🎯", "Rifler": "🔫", "IGL": "🧠"}
            embed = discord.Embed(title=f"⚽ TEAM: {team['name']}", description=f"👔 **{m['name']}**", color=0x9b59b6)
            embed.add_field(name="💳 Ngân sách", value=f"€{fm(m['wallet'])}", inline=True)
            embed.add_field(name="👥 Player", value=str(len(team["players"])), inline=True)
            embed.add_field(name="📅 Ngày tạo", value=team["created"], inline=True)
            if team["players"]:
                total = 0; txt = ""
                for pid in team["players"]:
                    p = market.get(pid)
                    if p:
                        ci = f" | HH: {p['contract']['end_date']}" if p.get("contract") else ""
                        txt += f"{emoji.get(p.get('role',''),'')} {p['name']}: €{fm(p['value'])}{ci}\n"
                        total += p["value"]
                embed.add_field(name="📋 Đội hình", value=txt, inline=False)
                embed.add_field(name="💎 Tổng", value=f"€{fm(total)}", inline=True)
            await ctx.send(embed=embed)
            return
    
    owned = [(uid, d) for uid, d in market.data["members"].items() if d["owner"] == str(member.id)]
    total = sum(d["value"] for _, d in owned)
    embed = discord.Embed(title=f"📊 DANH MỤC: {member.name}", color=0x9b59b6)
    embed.add_field(name="💳 Ví", value=f"€{fm(m['wallet'])}", inline=True)
    embed.add_field(name="💎 Tổng", value=f"€{fm(total)}", inline=True)
    embed.add_field(name="👥 Sở hữu", value=str(len(owned)), inline=True)
    if owned:
        txt = "\n".join([f"• {(ctx.guild.get_member(int(uid)).name if ctx.guild.get_member(int(uid)) else d['name'])}: €{fm(d['value'])}" for uid, d in owned[:15]])
        embed.add_field(name="📋 Danh sách", value=txt, inline=False)
    await ctx.send(embed=embed)

@bot.command(name='history')
async def history(ctx, limit: int = 5):
    txns = market.data["history"][-limit:]
    if not txns: await ctx.send("📜 Chưa có giao dịch!"); return
    
    embed = discord.Embed(title=f"📜 LỊCH SỬ ({len(txns)})", color=0xe67e22)
    for t in reversed(txns):
        if t["type"] == "sell":
            embed.add_field(name=f"🕐 {t['time']}", value=f"💰 BÁN: {t['seller']} bán {t['target']}\n€{fm(t['old_value'])} → €{fm(t['sell_price'])}", inline=False)
        elif t["type"] == "transfer":
            embed.add_field(name=f"🕐 {t['time']}", value=f"🔄 CHUYỂN NHƯỢNG: {t['target']} từ {t['seller_team']} sang {t['buyer_team']}\n€{fm(t['price'])} → €{fm(t['new_value'])} ({t['increase']})", inline=False)
        elif t["type"] == "sign":
            embed.add_field(name=f"🕐 {t['time']}", value=f"📝 KÝ: {t['buyer']} ({t['buyer_team']}) ký {t['target']}\n€{fm(t['price'])} → €{fm(t['new_value'])} ({t['increase']})", inline=False)
        else:
            embed.add_field(name=f"🕐 {t['time']}", value=f"🔄 MUA: {t['buyer']} mua {t['target']} từ {t['seller']}\n€{fm(t['price'])} → €{fm(t['new_value'])}", inline=False)
    await ctx.send(embed=embed)

@bot.command(name='pricehistory')
async def pricehistory(ctx, member: discord.Member):
    m = market.get(member.id)
    if not m: await ctx.send("❌ Chưa đăng ký!"); return
    embed = discord.Embed(title=f"📈 LỊCH SỬ GIÁ: {member.name}", color=0x3498db)
    embed.add_field(name="💰 Hiện tại", value=f"€{fm(m['value'])}", inline=False)
    for i, p in enumerate(m.get("price_history", [])[-5:]):
        embed.add_field(name=f"Lần #{len(m['price_history'])-5+i+1}", value=f"€{fm(p)}", inline=True)
    await ctx.send(embed=embed)

@bot.command(name='freeagents')
async def freeagents(ctx):
    free = market.get_free_agents()
    if not free: await ctx.send("❌ Không có Free Agent!"); return
    emoji = {"Awper": "🎯", "Rifler": "🔫", "IGL": "🧠"}
    embed = discord.Embed(title=f"🆓 FREE AGENTS ({len(free)})", color=0x2ecc71)
    for uid, d in free[:20]:
        mem = ctx.guild.get_member(int(uid)); name = mem.name if mem else d["name"]
        embed.add_field(name=f"{emoji.get(d.get('role',''),'')} {name}", value=f"€{fm(d['value'])} | {d['trades']} gd", inline=True)
    await ctx.send(embed=embed)

@bot.command(name='market')
async def market_cmd(ctx):
    is_weekend = datetime.now().strftime("%A") in ["Saturday", "Sunday"]
    last = market.data.get("last_price_update")
    next_up = (datetime.fromisoformat(last) + timedelta(days=1)).strftime("%d/%m/%Y %H:%M") if last else "Chưa rõ"
    players = sum(1 for m in market.data["members"].values() if not m.get("is_manager"))
    managers = sum(1 for m in market.data["members"].values() if m.get("is_manager"))
    free = len(market.get_free_agents())
    
    embed = discord.Embed(title="📊 THỊ TRƯỜNG", color=0x3498db)
    embed.add_field(name="📅", value="Cuối tuần" if is_weekend else "Ngày thường", inline=True)
    embed.add_field(name="🔄 Cập nhật tiếp", value=next_up, inline=True)
    embed.add_field(name="👥 Player", value=str(players), inline=True)
    embed.add_field(name="👔 Manager", value=str(managers), inline=True)
    embed.add_field(name="⚽ Team", value=str(len(market.data["teams"])), inline=True)
    embed.add_field(name="🆓 Free", value=str(free), inline=True)
    await ctx.send(embed=embed)

@bot.command(name='help')
async def help_cmd(ctx):
    embed = discord.Embed(title="📚 DANH SÁCH LỆNH", color=0x3498db)
    embed.add_field(name="🔧 ADMIN", value="`!register @tên [role]` `!setvalue @tên giá` `!addmoney @tên tiền` `!setrole @tên role` `!reset @tên` `!ban/unban @tên` `!forceupdate`", inline=False)
    embed.add_field(name="⚽ TEAM", value="`!createteam Tên` `!disband` `!myteam` `!teams`", inline=False)
    embed.add_field(name="📝 OFFER FREE AGENT", value="`!offer @tên giá hạn` `!accept ID` `!reject ID`", inline=False)
    embed.add_field(name="🔄 CHUYỂN NHƯỢNG", value="`!offertransfer @tên giá hạn` `!accepttransfer ID` `!rejecttransfer ID`", inline=False)
    embed.add_field(name="❌ HỦY", value="`!cancel ID` - Hủy offer đã gửi", inline=False)
    embed.add_field(name="📋 XEM OFFER", value="`!myoffers` - Offer đang chờ bạn\n`!pending` - Offer bạn đã gửi", inline=False)
    embed.add_field(name="👤 USER", value="`!buy @tên` `!sell @tên` `!value @tên` `!leaderboard` `!portfolio` `!history` `!pricehistory @tên` `!freeagents` `!market` `!help`", inline=False)
    await ctx.send(embed=embed)

# ==================== RUN ====================
if __name__ == "__main__":
    keep_alive()  # Thêm dòng này
    TOKEN = "MTUxOTYxNzI1OTY0MTc2NTk2NQ.GBPQO3.dgDAEpdY98_7r40g4qmhTapB6tqlOqid5seKt8"
    bot.run(TOKEN)