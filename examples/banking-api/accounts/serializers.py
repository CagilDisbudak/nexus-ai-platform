from decimal import Decimal

from rest_framework import serializers

from accounts.models import Account, Transaction


class AccountSerializer(serializers.ModelSerializer):
    class Meta:
        model = Account
        fields = ["id", "number", "currency", "balance", "daily_limit", "is_business", "created_at"]
        read_only_fields = fields


class TransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Transaction
        fields = ["id", "kind", "amount", "description", "created_at"]
        read_only_fields = fields


class TransactionCreateSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=Transaction.Kind.choices)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"))
    description = serializers.CharField(max_length=140, allow_blank=True, default="")


class DailyLimitSerializer(serializers.Serializer):
    daily_limit = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    used_today = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    remaining = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
